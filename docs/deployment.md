# Delivery and recovery

CALDERA has two separate delivery paths. Only the replay bundle is intended for public hosting. Live investigation, credentials and persistent services stay on one private host. A checked configuration alone does not establish a successful deployment.

## Free hosting decision

[GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site) supports a public repository on GitHub Free and can serve the entire recorded experience under its project subpath. A persistent database, worker and broker need a different host. [Render Free](https://render.com/docs/free) has sleep, storage and database lifetime limits that make it unsuitable for this deployment. Use an existing machine or an explicitly authorized Linux VM. Check registry, Actions and infrastructure quotas before dispatch. No remote provisioning is built in.

## Local validation

Use Docker Engine 28 or later with Compose v2.40.3 or compatible, Python 3.11, uv 0.13.13 and Node 22.14.0. Work in the repository root. The first two commands need no VM, credentials, image pulls or running daemon. They check loopback bindings, VM overrides, network isolation and rollback guards. They do not exercise container execution.

```sh
python deploy/check.py
python -m unittest discover -s deploy
uv sync --locked
uv run caldera setup
docker compose config -q
docker compose up --build -d --wait --wait-timeout 180
docker compose ps
docker compose run --rm --no-deps migrate
uv run caldera demo
docker compose stats --no-stream
docker system df
```

The one-shot migration should finish with exit code zero. Both services should answer GET /health/ready on 127.0.0.1 ports 8000 and 8001. The worker health check invokes its heartbeat command. Check `docker compose logs --tail 80 gateway feedback worker migrate` locally. Avoid sharing unredacted logs or printing full Compose configurations. PostgreSQL, Redis, Ollama and RabbitMQ including its management console have no published ports. Generated database and broker passwords must be URL-safe. Do not change them in place after volume initialization.

**Docker-only backend** from a POSIX shell, with an existing clean source checkout and Docker running

```sh
docker build -t caldera-setup:dev .
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/work" -w /work caldera-setup:dev caldera setup
docker compose up --build -d --wait
docker compose exec -T gateway caldera demo
```

Use the private model profile only for deliberate local inference. See [model setup](models.md). The VM override restricts services to offline inference and removes host model mounts. For startup and rollback tests use a distinct project on a clean host with ports 8000, 8001 and 8080 available. An ordinary project shutdown retains named volumes.

```sh
export COMPOSE_PROJECT_NAME="caldera-check-$(date +%s)"
docker compose up --build -d --wait
docker build -f deploy/Dockerfile -t caldera-proxy:check .
python deploy/rollout.py rehearse
docker compose down
```

Windows rehearsals store local release names in atomic pointer files to avoid requiring symlink privileges. The Linux VM uses symlinks. The rehearsal tags the two built images as earlier and later versions and runs a temporary separate project. It exercises a fresh migration, backup validation, proxy checks, synthetic smoke, and return to the earlier tags with an unchanged schema. It does not test cross-version code compatibility. It never removes named volumes. For a clean repeat use a new project. Record CPU, RAM, disk, `docker compose stats --no-stream` and timings on the intended machine with its workload. No VM capacity claim follows from these examples. Allow room for two image sets, PostgreSQL growth and backups. Offline mode requires no GPU.

## Automated checks and static publication

Push and pull request checks use locked dependencies, run Python and service tests, repeat migrations, exercise offline demos, build the proxy, rehearse rollback and stop the services. The dashboard then runs both builds, schema and release checks, and Chromium against static files. A successful run produces a downloadable **replay** artifact. Neither normal pushes nor pull requests publish images or deploy a site. The standard Verify job uses no model downloads or paid APIs. Separate path-filtered public-runner checks cover CPU-only Ollama, private MiniLM retrieval, load and stack-trace reconciliation. Their workflow files document the exact commands and triggers. No hosted inference key is available to any job.

To inspect the exact public artifact locally after an executed synthetic export, use a POSIX shell or PowerShell 7.4+ for UTF-8 redirection.

```sh
uv run caldera export-replay > dashboard/src/replays.json
cd dashboard
npm ci
npm run typecheck
npm test
npm run build:live
npm run build:replay
npm run verify
npx playwright install chromium
npm run browser
python -m http.server 4173 --bind 127.0.0.1 --directory dist/replay
```

Inspect the file list and browser network requests. Only bundled local assets should load. Exercise deep links and playback, check the recorded provenance, and require all six cases. An unavailable recording blocks release. Copy only `dashboard/dist/replay/` contents to a static root. Never upload the project root, source fixtures, or live distribution.

The public [replay](https://guna2007.github.io/CALDERA/) uses the gh-pages branch root. Only the audited replay files and .nojekyll belong there. The separate Actions-based workflow is an option if the source is changed.

For [GitHub Pages via Actions](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages), set Settings → Pages → Source to GitHub Actions. Restrict the github-pages environment to main, then dispatch **Publish replay** on main after authorization. Verify the deployment URL reported by the job using an unauthenticated browser. Retest on a subpath with the local services stopped. Use Settings → Pages → Unpublish site to remove the site. Remove or disable the workflow if publication is withdrawn.

## Private VM

Use a dedicated Linux account on an owner-managed Linux amd64 host with OpenSSH, Python 3.11, GNU tar, Docker and Compose. Restrict SSH at the firewall to approved management and deployment addresses. Do not expose database, broker, model, application or proxy ports to the Internet. Docker group access is effectively administrative. Restrict repository dispatch and environment approval accordingly.

1. Create `/srv/caldera/releases` owned by the deploy account with private permissions. Generate a fresh `/srv/caldera/.env` on that host with the setup command under a restrictive umask, keep mode 0600 and store an encrypted recovery copy independently. It needs INGEST_TOKEN, READ_TOKEN, REVIEW_TOKEN, POSTGRES_PASSWORD and RABBITMQ_PASSWORD. Never copy development secrets or add cloud API keys. Use the host's own read-only registry credentials if GHCR images are private.
2. Protect main and the **production** GitHub environment. Restrict it to main, require owner review, and use these environment secrets only there.

| Secret | Required value |
|---|---|
| VM_HOST | SSH hostname or IPv4 address on port 22 |
| VM_USER | Dedicated account with Docker access |
| VM_KEY | Private deployment key matching a restricted authorized key |
| VM_KNOWN_HOSTS | Complete known_hosts entry for VM_HOST verified out of band against the host console |

3. Dispatch **Release** on main. By default it only verifies and builds. With explicit permission select publish to push SHA-tagged backend and proxy images to GHCR. The **release** artifact records the commit and immutable SHA-256 image references. Retain that file and the corresponding images. Only the release job requests package writes.
4. Dispatch **Deploy private VM** on the same main commit with the numeric successful Release run ID. Keep dry_run enabled first. It verifies the successful manual run, exact SHA, workflow path, expected registry paths, digest formats and Compose projections without VM credentials. Missing or expired manifests fail closed. A changed main requires a fresh release. After explicit authorization dispatch with dry_run disabled and approve the protected environment. The workflow delivers the validated bundle over pinned SSH and runs the serialized deployment.
5. Inspect through `ssh -N -L 8080:127.0.0.1:8080 user@host`. Visit http://127.0.0.1:8080 and check both `/api/gateway/health/ready` and `/api/feedback/health/ready`. Live access requires the appropriate scoped tokens. For optional HTTPS, provision DNS and a separately restricted TLS gateway with owner approval. Require a VPN or equivalent authenticated boundary before forwarding to loopback. Keep both the live UI and its APIs behind that boundary.

## Backup, rollback and operator recovery

The project name stays `caldera-vm`. Named volumes pgdata, broker and cache survive container replacement. The deployment records the running image references, checks for drift, saves a PostgreSQL custom dump under `/srv/caldera/backups/`, then parses the full archive with pg_restore. Copy backups off-host to encrypted storage and regularly test recovery. Capturing PostgreSQL alone does not create an atomic broker snapshot. For disaster-recovery backups, quiesce ingestion, drain work, and snapshot durable volumes consistently with the database.

Deploy only backward-compatible expand-first migrations. Compose waits for the database, runs Alembic and starts services behind health checks. A synthetic demo follows readiness. The current release pointer advances after success. A failed smoke can return to previous images only when the database revision is confirmed unchanged. First deployment failures, unreadable revisions and incompatible changes require operator intervention. No automatic data restore occurs.

For a manual compatible rollback, run `bash /srv/caldera/current/deploy/rollback.sh` on the VM. It takes another backup and uses the recorded previous image digests. Check readiness and data after the switch. If the schema changed or recovery failed, restrict access, preserve the failed state and backups, and use a tested forward fix or operator-led restoration on a separate host.

**Isolated restore drill** from a release directory on a separate disposable host with a private .env and a copy of the dump. Use a fresh random project and a new database volume. Never direct this operation at a live database.

```sh
export COMPOSE_PROJECT_NAME="restore-$(date +%s)"
docker compose up -d --wait db
docker compose exec -T db pg_restore --exit-on-error --single-transaction -U caldera -d caldera < database.dump
docker compose exec -T db psql -U caldera -d caldera -c 'TABLE alembic_version'
docker compose exec -T db psql -U caldera -d caldera -c 'SELECT count(*) FROM alerts'
docker compose down
```

Compare the revision, counts, sample citations and feedback history to the backup inventory. Reconcile in-flight jobs and pending outbox records before any cutover. For VM shutdown run the following from `/srv/caldera/current`. It preserves the named volumes and backups.

```sh
docker compose -p caldera-vm --env-file /srv/caldera/.env --env-file images.env \
  -f compose.yaml -f deploy/compose.vm.yaml down
```
