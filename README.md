# platform-docs

Semantic documentation search via Qdrant vector store and FastMCP servers.

## Overview

This project provides an ETL pipeline and MCP servers for semantic search over developer documentation from multiple sources (Anthropic, LangChain, Prefect, FastMCP, PydanticAI, Zep, McpProtocol, Temporal, GoogleADK, DeepEval, ConfidentAI, and more).

**Two MCP Servers:**
- `platform-docs` - OpenAI embeddings (text-embedding-3-small, 1536d)
- `platform-docs-free` - FastEmbed (BAAI/bge-small-en-v1.5, 384d) - no API key required

## Quick Start

```bash
# 1. Install dependencies
uv sync

# 2. Configure environment
cp .env.example .env
# Edit .env with your Qdrant and OpenAI credentials

# 3. Run the ETL pipeline (manual CLI for initial setup; for blue-green production refreshes with alias promotion, use Kestra prod_refresh below)
uv run scripts/download_llms_raw.py           # Stage 1: Download llms.txt sources
uv run scripts/split_llms_pages.py            # Stage 2: Split into pages
uv run scripts/fetch_sitemap_pages.py         # Stage 2b: Fetch sitemap sources (Zep)
# Stage 3: Upload to the default collections queried by the MCP servers (split Anthropic to avoid OpenAI 5M TPM limits)
uv run scripts/upload_to_qdrant.py --batch-size 25 --workers 2
# OR free FastEmbed:
uv run scripts/upload_to_qdrant_fastembed.py --batch-size 25 --workers 2
```

## Project Structure

```
platform-docs/
├── src/
│   ├── platform_docs/           # MCP server (OpenAI embeddings)
│   └── platform_docs_free/      # MCP server (FastEmbed, free)
├── scripts/
│   ├── download_llms_raw.py     # Stage 1: Download llms.txt files
│   ├── split_llms_pages.py      # Stage 2: Parse into pages
│   ├── fetch_sitemap_pages.py   # Stage 2b: Fetch sitemap sources (Zep)
│   ├── upload_to_qdrant.py      # Stage 3a: Upload with OpenAI
│   ├── upload_to_qdrant_fastembed.py  # Stage 3b: Upload with FastEmbed
│   └── document_architecture.py # Deterministic AST architecture extractor
├── docs/
│   └── architecture/            # Generated architecture evidence & diagrams
├── tests/
│   └── test_mcp_server.py       # Live in-memory MCP tests (+ offline unit tests)
├── spikes/                      # Orchestration proofs-of-concept
│   ├── kestra/                  # Kestra flow + local stack (chosen orchestrator)
│   └── prefect/                 # Prefect equivalent (for the head-to-head)
├── data/                        # ETL data (gitignored)
│   ├── raw/                     # Downloaded llms.txt files
│   ├── interim/pages/           # Split documentation pages
│   └── processed/               # Upload manifests
├── fastmcp.json                 # Deploy config for OpenAI server
└── fastmcp-fastembed.json       # Deploy config for FastEmbed server
```

## ETL Pipeline

| Stage | Script | Output |
|-------|--------|--------|
| **Download** | `download_llms_raw.py` | `data/raw/{source}/llms-full.txt` |
| **Split** | `split_llms_pages.py` | `data/interim/pages/{source}/*.json` |
| **Fetch Sitemap** | `fetch_sitemap_pages.py` | `data/interim/pages/{source}/*.json` (Zep) |
| **Upload** | `upload_to_qdrant.py` | Qdrant `platform-docs` collection |
| **Upload (Free)** | `upload_to_qdrant_fastembed.py` | Qdrant `platform-docs-fastembed` collection |

## Orchestration (Kestra) — Recommended Production Path

The **recommended, most reliable way** to refresh Qdrant is the [Kestra](https://kestra.io) **`platform_docs/prod_refresh`** flow ([`spikes/kestra/flows/prod_refresh.yaml`](spikes/kestra/flows/prod_refresh.yaml)). It runs a full **blue-green production refresh** for either OpenAI (`platform-docs`) or FastEmbed (`platform-docs-fastembed`):

- Serialized (`concurrency: limit: 1`), refuses to reset any collection pointed to by a live alias.
- Runs `download_llms_raw.py` → `split_llms_pages.py` → `fetch_sitemap_pages.py` with retries.
- Uploads bulk sources (`--batch-size 25 --workers 2`) and `Anthropic` (`--batch-size 10 --workers 1`) into a **new versioned collection** (e.g., `platform-docs-v5`) using deterministic point IDs.
- Gates promotion with `verify_counts --exact --check-floors` against `spikes/kestra/source_baselines.json`, blocking bad upstream drops before any alias swap.
- Swaps the production alias only when `confirm=true`, leaving the previous collection intact as an instant rollback, and logs run telemetry to Postgres (`orchestration.pipeline_runs`).

A sandbox-only POC flow also lives in `spikes/kestra/flows/platform_docs_poc.yaml` (and the older head-to-head Prefect spike in `spikes/prefect/` is not maintained for production).

**Startup** (first time):

```bash
cd spikes/kestra
cp .env.example .env            # fill in Qdrant/OpenAI keys + basic-auth creds
docker compose up -d postgres && psql "$PLATFORM_DOCS_DB_URL" -f sql/001_orchestration_schema.sql
docker compose up -d            # Kestra dashboard → http://localhost:8080/ui/
# First run only: open the dashboard and complete the one-time admin setup
# (Kestra 1.x). Then load + run the flow — see spikes/kestra/README.md.
```

**Shutdown / reset:**

```bash
docker compose stop             # pause the stack (state + storage preserved)
docker compose up -d            # resume where you left off (restart: unless-stopped survives reboots)
docker compose down             # stop & remove containers (named volumes kept — DB + Kestra storage persist)
docker compose down -v          # full teardown, wipes the Postgres + Kestra-storage volumes
```

Run history, telemetry, and Kestra's internal storage persist across restarts via named volumes; only `down -v` discards them.

**Setup guides** (bring-up, gotchas, and the Google service-account browser flow): [Kestra walkthrough](docs/guides/kestra-setup-walkthrough.md) · [Prefect walkthrough](docs/guides/prefect-setup-walkthrough.md). A scheduled flow (`spikes/kestra/flows/docs_stats_sheet.yaml`) upserts a **documentation-stats Google Sheet** (source / URL / doc_count / dates / collection version).

Why Kestra over Prefect (both spiked end-to-end): native Google Sheets/Drive plugin, auth enforced by default, and a lighter single-container footprint — full analysis in [`docs/research/2026-07-22-orchestration-comparison.md`](docs/research/2026-07-22-orchestration-comparison.md) and the [retrospective](docs/retrospectives/2026-07-22-kestra-spike-retrospective.md).

## MCP Server Tools

Both servers expose the same tools:

- **`search_docs(query, k, source)`** - Semantic search with optional source filtering
- **`list_sources()`** - List available documentation sources with counts

## Architecture Evidence

Deterministic AST-extracted architecture facts, Mermaid diagrams, and source-scope cross-checks live in [`docs/architecture/`](docs/architecture/README.md):

```bash
python3 scripts/document_architecture.py write   # Regenerate docs/architecture/generated/
python3 scripts/document_architecture.py check   # Verify artifacts match source (enforced in CI)
```

## Testing

```bash
# Run offline test suite (no Qdrant/OpenAI calls)
uv run pytest tests/ --ignore=tests/test_mcp_server.py -v

# Run live in-memory MCP tests
uv run pytest tests/test_mcp_server.py -v

# Run HTTP server for manual testing
uv run python run_http_server.py
```

## Deployment

Deploy to FastMCP Cloud:

```bash
# OpenAI embeddings server
fastmcp deploy fastmcp.json

# FastEmbed server (free)
fastmcp deploy fastmcp-fastembed.json
```

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `QDRANT_API_URL` | Yes | Qdrant Cloud instance URL |
| `QDRANT_API_KEY` | Yes | Qdrant API key |
| `OPENAI_API_KEY` | For OpenAI server | OpenAI API key for embeddings |

## License

MIT License
