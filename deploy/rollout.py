"""Deploy a verified release or roll back to a recorded compatible predecessor."""

import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

from check import BASE, check, release, require


def compose(root, project, *args, **io):
    env = os.environ.copy()
    for key in ("BACKEND_IMAGE", "PROXY_IMAGE", "COMPOSE_FILE", "COMPOSE_PROFILES"):
        env.pop(key, None)
    return subprocess.run(
        ["docker", "compose", "-p", project, "--env-file", str(root.parent.parent / ".env"),
         "--env-file", "images.env", "-f", "compose.yaml", "-f", "deploy/compose.vm.yaml", *args],
        cwd=root, env=env, check=True, **io,
    ).stdout


def schema(root, project):
    revision = compose(
        root, project, "exec", "-T", "db", "psql", "-U", "caldera", "-d", "caldera", "-Atc",
        "SELECT version_num FROM alembic_version ORDER BY version_num", stdout=subprocess.PIPE,
    ).strip()
    require(bool(revision), "Unknown database revision")
    return revision


def snapshot(root, project):
    directory = root.parent.parent / "backups" / str(time.time_ns())
    directory.mkdir(parents=True, mode=0o700)
    with (directory / "running.txt").open("xb") as out:
        for service in ("gateway", "feedback", "worker", "proxy", "db", "rabbitmq", "redis"):
            cid = compose(root, project, "ps", "-q", service, stdout=subprocess.PIPE).strip()
            require(bool(cid), "Cannot identify running service")
            record = subprocess.check_output(
                ["docker", "inspect", "--format", "{{.Config.Image}} {{.Image}}", cid.decode()]
            )
            if service in ("gateway", "feedback", "worker", "proxy"):
                expected = "PROXY_IMAGE" if service == "proxy" else "BACKEND_IMAGE"
                require(f"{expected}={record.split()[0].decode()}" in
                        (root / "images.env").read_text().splitlines(), "Running image drift")
            out.write(service.encode() + b" " + record)
    shutil.copyfile(root / "images.env", directory / "images.env")
    archive = directory / "database.dump"
    with archive.open("xb") as out:
        compose(root, project, "exec", "-T", "db", "pg_dump", "-U", "caldera", "-Fc",
                "caldera", stdout=out)
    with archive.open("rb") as source:
        compose(root, project, "exec", "-T", "db", "pg_restore", "-f", "/dev/null", stdin=source)
    print(f"Verified backup {archive}")
    return schema(root, project)


def smoke(root, project):
    for route in ("", "api/gateway/health/ready", "api/feedback/health/ready"):
        with urlopen(f"http://127.0.0.1:8080/{route}", timeout=8) as response:
            require(response.status == 200, "Readiness probe failed")
    compose(root, project, "exec", "-T", "gateway", "caldera", "demo", stdout=subprocess.DEVNULL,
            timeout=180)


def selected(home, name):
    link = home / name
    if os.name == "nt" and link.is_file():
        return (home / "releases" / link.read_text(encoding="ascii")).resolve(strict=True)
    return link.resolve(strict=True) if link.is_symlink() else None


def point_to(home, target):
    # Local Windows rehearsals cannot assume Developer Mode symlink privileges.
    # The Linux VM always uses directory symlinks.
    if os.name == "nt":
        current = selected(home, "current")
        for name, release_dir in (("previous", current), ("current", target)):
            if release_dir:
                tmp = home / ("next-" + name)
                tmp.write_text(release_dir.name, encoding="ascii")
                tmp.replace(home / name)
        return
    if (home / "current").is_symlink():
        (home / "next-previous").symlink_to((home / "current").resolve(strict=True))
        (home / "next-previous").replace(home / "previous")
    (home / "next-current").symlink_to(target)
    (home / "next-current").replace(home / "current")


def launch(target, project):
    compose(target, project, "up", "--no-build", "-d", "--wait", "--wait-timeout", "180")
    smoke(target, project)


def apply(home, project, target, rollback=False, local=False):
    current = selected(home, "current")
    require((home / ".env").is_file(), "Missing host secrets")
    require(target.parent == home / "releases" and target != current, "Invalid release")
    if not local:
        compose(target, project, "pull", "gateway", "worker", "feedback", "proxy", "migrate")
    before = None
    if current:
        before = snapshot(current, project)
        require(before == (current / "schema").read_bytes(), "Unexpected database revision")
    else:
        require(not rollback, "No deployment to roll back")
        volumes = subprocess.check_output(
            ["docker", "volume", "ls", "-q", "--filter", f"label=com.docker.compose.project={project}"]
        )
        require(not volumes.strip(), "Existing volumes with no known release. Recover manually.")
    if rollback:
        require(before == (target / "schema").read_bytes(), "Schema changed. Operator required.")
    try:
        launch(target, project)
        (target / "schema").write_bytes(schema(target, project))
    except (subprocess.SubprocessError, OSError, SystemExit):
        if current and before == schema(target, project):
            print("Unchanged schema. Reinstating prior images.")
            launch(current, project)
        else:
            print("No safe image rollback. Operator recovery required.")
        raise
    point_to(home, target)


def rehearse():
    """Use a separate local project with two tags for each already-built image."""
    original = os.environ.get("COMPOSE_PROJECT_NAME", BASE.name.lower())
    project = f"drill{time.time_ns()}"
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp)
        shutil.copyfile(BASE / ".env", home / ".env")
        try:
            for version in ("earlier", "later"):
                target = home / "releases" / version
                (target / "deploy").mkdir(parents=True)
                for file in ("compose.yaml", "deploy/compose.vm.yaml"):
                    shutil.copyfile(BASE / file, target / file)
                with (target / "images.env").open("x") as output:
                    for name, source in (("backend", f"{original}-backend:dev"),
                                         ("proxy", "caldera-proxy:check")):
                        ref = f"{project}-{name}:{version}"
                        subprocess.run(["docker", "tag", source, ref], check=True)
                        print(f"{name.upper()}_IMAGE={ref}", file=output)
                apply(home, project, target, local=True)
            apply(home, project, selected(home, "previous"), rollback=True, local=True)
            require(selected(home, "current").name == "earlier", "Rollback failed")
        finally:
            if (target / "images.env").is_file():
                compose(target, project, "down")


def main():
    os.umask(0o077)
    if sys.argv[1:] == ["rehearse"]:
        rehearse()
        return
    import fcntl

    home = Path("/srv/caldera")
    with (home / "deploy.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rollback = sys.argv[1:] == ["rollback"]
        if rollback:
            target = (home / "previous").resolve(strict=True)
            sha = (target / "images.env").read_text().splitlines()[0].removeprefix("RELEASE_SHA=")
        else:
            require(len(sys.argv) == 3 and sys.argv[1] == "deploy", "Expected deploy COMMIT_SHA")
            target, sha = BASE, sys.argv[2]
        check(release(target / "images.env", sha))
        apply(home, "caldera-vm", target, rollback=rollback)


if __name__ == "__main__":
    main()
