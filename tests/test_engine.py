import os
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from caldera.worker import knowledge, providers, signals
from caldera.worker.engine import MemoryStore, investigate, verify


def events(name="pool"):
    return [dict(a, id=f"e{i}") for i, a in enumerate(signals.scenario(name))]


class Gate(unittest.TestCase):
    def test_boundary(self):
        for score, expected in [(74, False), (75, True)]:
            points = {"direct": 40, "corroboration": 25, "other": score - 65}
            self.assertEqual(signals.allowed(points, [], True), expected)
            self.assertFalse(signals.allowed(points, ["conflict"], True))
            self.assertFalse(signals.allowed(points, [], False))
        self.assertFalse(signals.allowed(signals.rubric(True, False, True, True), [], True))

    def test_templates_codes_time_bounds_and_vectors(self):
        a = events()[0]
        rows = [
            dict(a, id=str(i), message=m)
            for i, m in enumerate(
                ["Timeout 503 request=foo", "Timeout 503 request=bar", "Slow 503", "Slow 504"]
            )
        ]

        def vectors(texts):
            self.assertEqual(len(texts), 3)
            return [[1.0, 0.0]] * len(texts)

        result = signals.cluster(rows, vectors)
        self.assertEqual([g["count"] for g in result], [3, 1])
        self.assertEqual(result[0]["example_ids"], ["0", "1", "2"])
        self.assertNotIn("foo", result[0]["template"])
        self.assertIn("foo", rows[0]["message"])

    def test_limits(self):
        rows = events()
        rows[0]["occurred_at"] = "2000-01-01T00:00:00Z"
        with self.assertRaises(ValueError):
            signals.ordered(rows)
        with patch.object(knowledge, "models", return_value=None):
            chunks = list(knowledge.chunks(" ".join(str(i) for i in range(331))))
            self.assertEqual([len(c.split()) for c in chunks], [180, 180, 31])
            self.assertEqual(chunks[0].split()[-30:], chunks[1].split()[:30])
        self.assertEqual(knowledge.fuse(["a", "b"], ["b", "c"])[0], "b")

    def test_circuit(self):
        c = providers.Circuit()
        with patch("time.monotonic", return_value=10):
            for _ in range(3):
                self.assertTrue(c.enter())
                c.finish(True)
            self.assertFalse(c.enter())
            c.finish()
            self.assertFalse(c.enter())
        with patch("time.monotonic", return_value=40):
            self.assertTrue(c.enter())
            self.assertFalse(c.enter())
            c.finish()
            self.assertTrue(c.enter())


@patch.dict(os.environ, CALDERA_MODE="offline")
class Investigations(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        providers.CIRCUITS.clear()
        self.store = MemoryStore()

    async def test_unsupported_signal_or_mixed_deployments(self):
        for pos, override in [
            (0, {"message": "Connection pool exhaustedness"}),
            (1, {"message": "Pool utilization 100%ish"}),
            (1, {"deployment_id": "another-build"}),
        ]:
            rows = events()
            rows[pos].update(override)
            result = await investigate("mixed", 1, rows)
            self.assertEqual(result["outcome"], "inconclusive")
            self.assertIsNone(result["root_cause"])

    async def test_scenarios(self):
        for name, expected in [
            ("cascade", "diagnosed"),
            ("deploy", "diagnosed"),
            ("ambiguous", "inconclusive"),
            ("outage", "degraded"),
        ]:
            result = await investigate(name, 1, events(name), outage=name == "outage")
            self.assertEqual(result["outcome"], expected)
            self.assertEqual(result["root_cause"] is None, expected != "diagnosed")
            self.assertTrue(result["simulated"])
            self.assertNotIn("rb-stale", result["runbook_ids"])
            if name == "cascade":
                self.assertEqual(result["root_cause"], "auth: connection pool exhaustion")
                self.assertEqual(len(result["evidence_ids"]), 4)
            if name == "deploy":
                self.assertEqual(result["suspect_commit"], "a0471bf")

    async def seed(self):
        a = events()
        result = await investigate("first", 1, a, session=self.store)
        await verify(self.store, a, result, {"rating": "helpful"})
        self.assertFalse(self.store.rows)
        review = {
            "verified": True,
            "reviewer": "tester",
            "corrected_cause": result["root_cause"],
            "resolution": "Checked pool budget",
            "evidence_ids": result["evidence_ids"],
        }
        await verify(self.store, a, result, review)
        await verify(self.store, a, result, review)
        self.assertEqual(len(self.store.rows), 1)

    async def test_reuse_needs_context(self):
        await self.seed()
        redis = AsyncMock()
        redis.get.side_effect = ConnectionError()
        result = await investigate("second", 1, events(), session=self.store, redis=redis)
        self.assertEqual(result["prior_incident_id"], "first")
        self.assertEqual(result["cache_status"], "hit")
        for key, value in [
            ("deployment_id", None),
            ("deployment_id", "other"),
            ("environment", "elsewhere"),
        ]:
            rows = [dict(a, **{key: value}) for a in events()]
            result = await investigate("third", 1, rows, session=self.store)
            self.assertNotEqual(result["cache_status"], "hit")
        self.store.rows[0]["active"] = False
        result = await investigate("last", 1, events(), session=self.store)
        self.assertNotEqual(result["cache_status"], "hit")

    async def test_conflicting_and_repeated_evidence(self):
        await self.seed()
        for change in [
            {"source": "synthetic"},
            {"message": "Healthy"},
            {"message": "OOM kills increased"},
        ]:
            rows = events()
            rows[1].update(change)
            result = await investigate("new", 1, rows, session=self.store)
            self.assertIsNone(result["root_cause"])
            self.assertEqual(result["cache_status"], "bypass")

    @patch.dict(os.environ, CALDERA_MODE="ollama")
    async def test_fake_citations_timeout_and_correction(self):
        for failure in [httpx.ReadTimeout("timeout"), TimeoutError()]:
            providers.CIRCUITS.clear()
            with patch.object(providers, "remote", side_effect=failure) as remote:
                result = await investigate("timeout", 1, events())
                self.assertEqual(result["outcome"], "degraded")
                self.assertEqual(remote.await_count, 2)
        providers.CIRCUITS.clear()
        bad = ('{"cause":"orders: connection pool exhaustion","evidence_ids":["fake"]}', 20, 10)
        good = ('{"cause":"orders: connection pool exhaustion","evidence_ids":["e0","e1"]}', 20, 10)
        for final, expected in [(bad, "degraded"), (good, "diagnosed")]:
            with patch.object(providers, "remote", side_effect=[bad, final]) as remote:
                result = await investigate("test", 1, events())
                self.assertEqual(result["outcome"], expected)
                self.assertEqual(result["token_usage"], {"input": 40, "output": 20})
                self.assertEqual(remote.await_count, 2)
                self.assertNotIn("fake", result["evidence_ids"])

    async def test_vector_outage(self):
        with (
            patch.object(knowledge, "models", return_value=True),
            patch.object(knowledge, "embed", side_effect=RuntimeError("offline")),
        ):
            result = await investigate("test", 1, events())
            self.assertEqual(result["outcome"], "diagnosed")
            self.assertIn("Embedding failed.", result["limitations"])

    @patch.dict(os.environ, CALDERA_MODE="ollama")
    async def test_malformed_provider_counts_degrade(self):
        with patch.object(providers, "remote", return_value=("{}", None, 1)):
            result = await investigate("bad", 1, events())
            self.assertEqual(result["outcome"], "degraded")

    async def test_reject_invalid_envelopes(self):
        from caldera.worker.main import handle

        for kind, body in [("unknown", b"a" * 32), ("job", b"bad"), ("alert", b"\xff")]:
            msg = AsyncMock(type=kind, body=body)
            await handle(msg)
            msg.reject.assert_awaited_once_with(requeue=False)

    async def test_stale_version_during_redis_lookup(self):
        await self.seed()
        redis = AsyncMock()
        redis.get.return_value = None
        with patch.object(knowledge, "current", side_effect=[1, 2]):
            match = await knowledge.fetch_previous_incidents(
                self.store, redis, events(), None, self.store.rows[0]["cause"], "next", []
            )
        self.assertIsNone(match)
        self.assertEqual(redis.set.await_args.kwargs["ex"], 3600)

    async def test_zero_budget(self):
        with patch.dict(
            os.environ,
            CALDERA_BUDGET_CENTS="0",
            CALDERA_APPROVED_ENDPOINT=providers.OPENAI_URL,
            CALDERA_ALLOW_HOSTED="yes",
            CALDERA_RATE_ACK="gpt-4o-mini:0.15:0.60",
            OPENAI_API_KEY="disabled",
        ):
            self.assertFalse(await providers.reserve(AsyncMock()))
