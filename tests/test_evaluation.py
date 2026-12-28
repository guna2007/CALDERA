import asyncio
import json

from caldera.feedback import evaluation
from caldera.worker import knowledge, providers


def test_token_trial_aggregates_typed_citations(monkeypatch):
    monkeypatch.setenv("CALDERA_MODE", "ollama")
    monkeypatch.setenv("CALDERA_TOKEN_TRIAL", "yes")
    monkeypatch.setattr(knowledge, "models", lambda: True)
    monkeypatch.setattr(knowledge, "embed", lambda texts: [[1.0, 0.0] for _ in texts])

    async def search(*args):
        return [knowledge.Passage(id="guide", text="Pool guide")]

    async def remote(mode, model, messages, session, *, evidence_limit):
        assert evidence_limit == 1
        events = json.loads(messages[1]["content"])["events"]
        assert events and all(e["id"] and e["service"] for e in events)
        response = {"cause": None, "evidence_ids": [events[0]["id"]]}
        return json.dumps(response), 100, 20

    monkeypatch.setattr(knowledge, "search_runbooks", search)
    monkeypatch.setattr(providers, "remote", remote)
    rows = [row for row in evaluation.stack_inputs() if row["trace_id"] == "trace-0"][:120]
    trial = asyncio.run(evaluation.token_trial(rows))
    assert trial["status"] == "measured local tokens"
    assert trial["arms"]["raw"]["aggregation_calls"] > 0
    assert trial["arms"]["basic_rag"]["aggregation_calls"] > 0
    assert trial["arms"]["full"]["calls"] == 1
    for arm in trial["arms"].values():
        assert arm["input"] == 100 * arm["calls"]
        assert arm["output"] == 20 * arm["calls"]
