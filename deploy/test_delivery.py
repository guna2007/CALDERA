"""Guard rails that can run without a Docker daemon or remote credentials."""

import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import check
import rollout


class Delivery(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.old = self.home / "releases" / "one"
        self.new = self.home / "releases" / "two"
        self.old.mkdir(parents=True)
        self.new.mkdir()
        (self.home / ".env").touch()
        self.sha = "a" * 40
        self.manifest = self.new / "images.env"
        self.lines = [
            f"RELEASE_SHA={self.sha}",
            f"BACKEND_IMAGE={check.REGISTRY}/backend@sha256:" + "b" * 64,
            f"PROXY_IMAGE={check.REGISTRY}/proxy@sha256:" + "c" * 64,
        ]

    def test_release(self):
        self.manifest.write_text("\n".join(self.lines))
        self.assertEqual(len(check.release(self.manifest, self.sha)), 2)
        with self.assertRaises(SystemExit):
            check.release(self.manifest, "c" * 40)
        for invalid in (
            "ghcr.io/other/backend@sha256:" + "b" * 64,
            f"{check.REGISTRY}/backend:main",
            "bad\nOTHER=variable",
        ):
            self.manifest.write_text(
                "\n".join((self.lines[0], "BACKEND_IMAGE=" + invalid, self.lines[2]))
            )
            with self.assertRaises(SystemExit):
                check.release(self.manifest, self.sha)

    @patch("rollout.snapshot", return_value=b"001")
    @patch("rollout.launch")
    @patch("rollout.schema")
    def test_rollback_requires_unchanged_schema(self, schema, launch, _):
        (self.old / "schema").write_bytes(b"001")
        failure = subprocess.CalledProcessError(1, "smoke")
        for after, expected in ((b"002", [self.new]), (b"001", [self.new, self.old])):
            schema.return_value = after
            launch.reset_mock()
            launch.side_effect = [failure, None]
            with (
                patch.object(Path, "is_symlink", return_value=True),
                patch.object(Path, "resolve", return_value=self.old),
                self.assertRaises(subprocess.CalledProcessError),
            ):
                rollout.apply(self.home, "test", self.new, local=True)
            self.assertEqual([call.args[0] for call in launch.call_args_list], expected)

    def test_no_first_deployment_over_existing_volumes(self):
        with (
            patch.object(subprocess, "check_output", return_value=b"existing-volume"),
            self.assertRaises(SystemExit),
        ):
            rollout.apply(self.home, "test", self.new, local=True)

    def test_no_recovery_without_previous_version(self):
        with self.assertRaises(SystemExit):
            rollout.apply(self.home, "test", self.new, local=True, rollback=True)
