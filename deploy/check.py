"""Validate image provenance and both Compose projections without printing secrets."""

import json
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

BACKEND = ("gateway", "feedback", "worker", "migrate")
BASE = Path(__file__).resolve().parents[1]
REGISTRY = "ghcr.io/guna2007/caldera"


def require(ok: bool, message: str):
    if not ok:
        raise SystemExit(message)


def release(path: Path, sha: str) -> dict[str, str]:
    require(re.fullmatch("[a-f0-9]{40}", sha) is not None, "Invalid SHA")
    lines = path.read_text("ascii").splitlines()
    require(len(lines) == 3 and lines[0] == f"RELEASE_SHA={sha}", "Release mismatch")
    result = {}
    for image, line in zip(("backend", "proxy"), lines[1:], strict=True):
        key = f"{image.upper()}_IMAGE"
        prefix = f"{key}={REGISTRY}/{image}@sha256:"
        require(re.fullmatch(re.escape(prefix) + "[a-f0-9]{64}", line) is not None,
                f"Invalid {image} digest or repository")
        result[key] = line.split("=", 1)[1]
    return result


def projection(env: dict[str, str], vm: bool) -> dict:
    cmd = ["docker", "compose", "-p", "caldera-check", "-f", "compose.yaml"]
    if vm:
        cmd.extend(["-f", "deploy/compose.vm.yaml"])
    cmd.extend(["config", "--format", "json"])
    # Keep the complete config (including substituted credentials) off stdout.
    return json.loads(subprocess.check_output(cmd, env=env, cwd=BASE))


def check(refs: dict[str, str]):
    env = os.environ.copy()
    env.update(refs)
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    for key in ("POSTGRES_PASSWORD", "RABBITMQ_PASSWORD", "INGEST_TOKEN",
                "READ_TOKEN", "REVIEW_TOKEN"):
        env[key] = secrets.token_hex()
    for vm in (False, True):
        cfg = projection(env, vm)
        services = cfg["services"]
        published = [(name, p["host_ip"], int(p["published"]), p["target"])
                     for name, service in services.items() for p in service.get("ports", [])]
        expected = ([("proxy", "127.0.0.1", 8080, 8080)] if vm else
                    [("gateway", "127.0.0.1", 8000, 8000),
                     ("feedback", "127.0.0.1", 8001, 8001)])
        require(sorted(published) == sorted(expected), "Unexpected listener")
        if vm:
            require(cfg["networks"]["default"]["internal"], "Data network exposed")
            require(services["proxy"]["image"] == refs["PROXY_IMAGE"], "Invalid proxy")
            for name in BACKEND:
                svc = services[name]
                require(svc["image"] == refs["BACKEND_IMAGE"], "Invalid backend")
                require(not svc.get("build") and not svc.get("volumes"), "Local config leak")
                require(svc["environment"]["CALDERA_MODE"] == "offline", "Unsafe VM mode")


if __name__ == "__main__":
    if len(sys.argv) == 1:
        images = {f"{key.upper()}_IMAGE": f"{REGISTRY}/{key}@sha256:" + "0" * 64
                  for key in ("backend", "proxy")}
    elif len(sys.argv) == 3:
        images = release(Path(sys.argv[1]), sys.argv[2])
    else:
        raise SystemExit("usage: python deploy/check.py [images.env commit-sha]")
    check(images)
    print("Both Compose configurations validated")
