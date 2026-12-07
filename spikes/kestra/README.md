# Kestra Spike — platform-docs ETL

A local, self-contained Kestra proof-of-concept that runs the platform-docs ETL
(download → split → upload → verify → promote) with retries, a **promotion gate**
that blocks a bad alias swap, Postgres-backed run telemetry, and optional
**Google Drive** run-report upload. It writes to **POC collections/aliases only**
— production `*-v2` collections and their aliases are never touched.

## Components

| File | Role |
|---|---|
| `docker-compose.yml` | Dedicated local Postgres (`platform_docs`, host port `${KESTRA_POSTGRES_PORT:-5434}`; keep `PLATFORM_DOCS_DB_URL` in `.env` matching if overridden) + Kestra (`v1.3.29`, port 8080) |
| `sql/001_orchestration_schema.sql` | `orchestration` (telemetry) + `kestra_system` (Kestra internals) schemas |
| `flows/platform_docs_poc.yaml` | The Kestra flow (`platform_docs.poc`) |
| `poc_config.py` | Production-safety constants + `expected_doc_count` |
| `verify_counts.py` | Promotion gate (exit 1 on shortfall) |
| `alias_swap.py` | Guarded sandbox alias swap (refuses production aliases) |
| `report.py` | Renders the run-summary markdown uploaded to Drive |

## Security (local dev spike — read before exposing)

This stack is designed to run **only on `localhost`**. Both ports are bound to
`127.0.0.1` in the compose file. Do not weaken that without adding auth first.

- **Kestra OSS has no authentication**, and its flows execute arbitrary shell in
  the container. Anyone who can reach port 8080 can run code. Keep it localhost-only;
  never place this behind a public/LAN ingress without EE/OIDC auth.
- **The repo is bind-mounted** into the Kestra container so `uv run scripts/...`
  works. That mount includes any repo-root `.env` (real API keys). Treat the
  container as trusted, never load untrusted flows, and don't share the host.
- **Postgres** uses throwaway `kestra/kestra` creds and a local named volume — fine
  for a disposable localhost spike; not a template for anything shared. `down -v`
  wipes it.
- `user: root` is set because the in-container `uv` install needs it; acceptable
  given the localhost-only, single-user trust model above.

## Prerequisites

- Docker running.
- Repo `.env`-style keys: `QDRANT_API_URL`, `QDRANT_API_KEY`, `OPENAI_API_KEY`.
- For Drive reporting **only**: a Google **service account** (see below).

## Run it

```bash
cd spikes/kestra
cp .env.example .env          # then fill in the values

# 1. Start Postgres and apply the schema (creates both schemas before Kestra migrates)
docker compose up -d postgres
sleep 5
psql "$PLATFORM_DOCS_DB_URL" -f sql/001_orchestration_schema.sql

# 2. Start Kestra (confirm the pinned image tag first — see Version pin)
docker compose up -d
sleep 20
curl -sf http://localhost:8080/api/v1/version && echo " <- kestra up"

# 3. Ensure uv is available inside the container
docker compose exec kestra bash -lc 'which uv || (curl -LsSf https://astral.sh/uv/install.sh | sh)'

# 4. Load the flow
docker compose exec kestra kestra flow validate /app/spikes/kestra/flows/platform_docs_poc.yaml
docker compose exec kestra kestra flow namespace update platform_docs /app/spikes/kestra/flows

# 5. Run it (happy path, no Drive)
docker compose exec kestra kestra flow execute platform_docs poc
```

Reset everything (Postgres uses a named volume, so it survives `down`):
`docker compose down -v`.

## Version pin

Do **not** use `kestra/kestra:latest`. Pin an explicit tag. The **standard**
image (`v1.3.29`, aka `v1.3` / `latest-lts`, ~3 GB) already bundles the plugins
we need (`io.kestra.plugin.jdbc.postgresql` + `googleworkspace`) — do **not** use
the lighter `-no-plugins` variant. Kestra 1.3+ bundles Java 25 inside the image
(no host JDK needed). Re-check the current 1.3-line patch tag on Docker Hub
(`kestra/kestra` tags) before running and bump the pin if needed.

## Google Drive reporting (optional)

The flow uploads a run-summary markdown to a test Drive folder when run with
`upload_to_drive=true`. This needs a Google **service account** (Kestra's
Workspace plugin does not accept user OAuth/ADC creds):

1. In Google Cloud, create a service account and **enable the Google Drive API**.
2. Download its JSON key.
3. **Share** the Drive folder `1WSgQQCMT9tgnM-108HtyXfIUZtgliBwR` with the service
   account's email (e.g. `name@project.iam.gserviceaccount.com`) as **Editor**.
4. Put `SECRET_GOOGLE_SERVICE_ACCOUNT=<base64 of the JSON>` in `.env`
   (`base64 -w0 < service-account.json`).
5. Run with the flag:
   `docker compose exec kestra kestra flow execute platform_docs poc --inputs '{"upload_to_drive": true}'`

The upload task is `allowFailure: true`, so a Drive misconfiguration never fails
an otherwise-successful pipeline run — the report just won't appear.
