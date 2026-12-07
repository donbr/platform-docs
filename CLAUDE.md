# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Platform-docs is an ETL pipeline and MCP server deployment for semantic documentation search. It downloads, processes, and indexes developer documentation from multiple sources, then serves semantic search via FastMCP servers.

**Core Components:**
- **ETL Pipeline** (`scripts/`) - Download → Split → Upload workflow
- **MCP Servers** (`src/`) - Two servers with different embedding strategies
- **Qdrant Collections** - `platform-docs` (OpenAI) and `platform-docs-fastembed` (free)

## Environment Setup

```bash
uv sync                    # Install dependencies
cp .env.example .env       # Configure credentials
```

**Required Environment Variables:**
- `QDRANT_API_URL` - Qdrant Cloud URL
- `QDRANT_API_KEY` - Qdrant API key
- `OPENAI_API_KEY` - For OpenAI embeddings (optional for FastEmbed server)

## Common Commands

### ETL Pipeline
```bash
uv run scripts/download_llms_raw.py           # Download all sources
uv run scripts/split_llms_pages.py            # Split into pages
uv run scripts/fetch_sitemap_pages.py         # Fetch sitemap sources (Zep)
uv run scripts/upload_to_qdrant.py            # Upload (OpenAI embeddings)
uv run scripts/upload_to_qdrant_fastembed.py  # Upload (FastEmbed, free)

# Upload specific source only
uv run scripts/upload_to_qdrant.py --sources GoogleADK

# Dry run (no actual upload)
uv run scripts/upload_to_qdrant.py --dry-run
```

**Parallelism note:** the default `--batch-size 100 --workers 4` hits OpenAI's 5M TPM on full-corpus uploads and can also trigger Qdrant Cloud gRPC connection resets on FastEmbed. Failed batches are **silently skipped** (script exits 0 with a `Successful: N` count). For full refreshes, prefer `--batch-size 25 --workers 2`; for large-doc sources (Anthropic alone), use `--batch-size 10 --workers 1`. See `docs/VECTOR_DB_REFRESH_GUIDE.md` "Pitfall 6" for the full recovery pattern.

### Testing & Architecture Checks
```bash
uv run pytest tests/ --ignore=tests/test_mcp_server.py -v  # Offline unit tests (CI)
uv run pytest tests/test_mcp_server.py -v                  # Live in-memory MCP tests
uv run python run_http_server.py                           # HTTP server for testing
python3 scripts/document_architecture.py write             # Regenerate docs/architecture/generated/
python3 scripts/document_architecture.py check             # Verify architecture evidence matches source
```

### Deployment
```bash
fastmcp deploy fastmcp.json                    # Deploy OpenAI server
fastmcp deploy fastmcp-fastembed.json          # Deploy FastEmbed server
```

## Architecture

### ETL Pipeline Stages

1. **Download** (`download_llms_raw.py`)
   - Async downloads from 13+ documentation sources
   - Outputs to `data/raw/{Source}/llms-full.txt`
   - Generates `manifest.json` with download status

2. **Split** (`split_llms_pages.py`)
   - Five splitting strategies based on source format (exact source→strategy mapping lives in the `SOURCES_*` constants at the top of the file):
     - URL Pattern: `# Title\nSource: URL`, `# Title\n\nURL: URL`, or `Source: URL\n\n# Title` (LangChain, Anthropic, Prefect, FastMCP, McpProtocol, Kestra, ConfidentAI)
     - Header-Only: `# Title` (PydanticAI, GoogleADK, OpenAI, Vue, Supabase)
     - Multi-Level: `#` and `##` headers (Temporal)
     - Grok: `===/path===` delimiters (Grok)
     - Inline-Path: `# Title (/path)` mapped to a canonical base URL (DeepEval)
   - Pages shorter than `MIN_CONTENT_LENGTH` (200 chars) are **dropped** as API-reference stubs so they don't dominate top-k for short queries.
   - Outputs to `data/interim/pages/{Source}/*.json`

2b. **Fetch sitemap sources** (`fetch_sitemap_pages.py`)
   - Sources in `SITEMAP_SOURCES` (Zep) bypass download/split: pages are fetched per URL from the sitemap (`.md` variant) and written directly to `data/interim/pages/{Source}/`, rejecting soft-404s and stubs, with a per-source `manifest.json` the uploaders fall back to.

3. **Upload** (`upload_to_qdrant.py` or `upload_to_qdrant_fastembed.py`)
   - Batch embedding and upload to Qdrant
   - Parallel processing with ThreadPoolExecutor
   - OpenAI embedding config is centralized in `scripts/embedding_config.py` (`get_embeddings()`, text-embedding-3-small @ 1536d)
   - Per-page metadata written to Qdrant: `source_name`, `title`, `source_url`, `doc_id` (`{source_name}_{page_num}`), plus hierarchy fields for multi-level sources

### MCP Servers

| Server | Collection | Embeddings | API Key Required |
|--------|------------|------------|------------------|
| `src/platform_docs/` | `platform-docs` | OpenAI text-embedding-3-small (1536d) | Yes |
| `src/platform_docs_free/` | `platform-docs-fastembed` | BAAI/bge-small-en-v1.5 (384d) | No |

Both `server.py` files define the same two tools but point at different collections/embeddings; keep them in sync when changing tool behavior.

**Tools Exposed:**
- `search_docs(query, k, source)` - Semantic search with optional filtering. `k` is clamped to 1–20 (default 5); previews are truncated to the first 1000 chars.
- `list_sources()` - List available sources with document counts (scrolls the whole collection counting `metadata.source_name`)

**Source filtering caveat:** `source=` filters on the `metadata.source_name` payload key. If Qdrant has no payload index on that field, the filtered search raises "Index required" — the server catches this and falls back to an unfiltered search (fetching `k*3`) then filters in Python. For reliable/efficient filtering, create a payload index on `metadata.source_name` in the collection.

## Adding New Documentation Sources

1. Add source URL to `SOURCES` dict in `scripts/download_llms_raw.py`
2. Add source to appropriate pattern list in `scripts/split_llms_pages.py`:
   - `SOURCES_WITH_URL` - Has `Source: URL` line
   - `SOURCES_HEADER_ONLY` - Just `# Title` headers
   - `SOURCES_MULTI_LEVEL` - Splits on `#` and `##`
   - If the source only publishes a sitemap (no `llms-full.txt`), skip steps 1-2 and add it to `SITEMAP_SOURCES` in `scripts/fetch_sitemap_pages.py` instead (plus a floor in `spikes/kestra/source_baselines.json`)
3. Run the pipeline: download → split → fetch sitemap sources → upload

## Data Directory Structure

```
data/
├── raw/                    # Downloaded llms.txt files
│   ├── {Source}/
│   │   ├── llms.txt
│   │   └── llms-full.txt
│   └── manifest.json
├── interim/pages/          # Split pages
│   ├── {Source}/
│   │   └── *.json
│   └── manifest.json
└── processed/              # Upload manifests
    └── upload_manifest.json
```

## Testing Strategy

- **In-memory tests** - FastMCP Client tests (fast, no network server)
- **HTTP tests** - Transport layer validation
- Run tests before deployment to catch issues early

## Orchestration (Kestra) — Production Path

The **recommended production refresh path** is the Kestra **`platform_docs/prod_refresh`** flow (`spikes/kestra/flows/prod_refresh.yaml`), running on the local Docker Compose stack (`spikes/kestra/docker-compose.yml`: Postgres + Kestra `v1.3.29` on `http://127.0.0.1:8080/ui/`, basic auth in gitignored `spikes/kestra/.env`).

- **What `prod_refresh` does:** blue-green refresh into a **new versioned collection** (required input `target_collection`, e.g. `platform-docs-v5`; `reset_target` refuses any collection a live alias points to). Runs `download_llms_raw.py` → `split_llms_pages.py` → `fetch_sitemap_pages.py` → `upload_bulk` (`--batch-size 25 --workers 2`) → `upload_anthropic` (`--batch-size 10 --workers 1`) → `verify_counts --exact --check-floors` → `prod_alias_swap` (only when `confirm=true`), recording telemetry in `orchestration.pipeline_runs`. Works for either OpenAI (`platform-docs`) or FastEmbed (`platform-docs-fastembed`).
- **Safety & idempotency:** uploaders use deterministic UUID5 point IDs (`doc_id`), retry transient 429s/gRPC errors, and validate collection vector dimensions before embedding; `concurrency: limit: 1` prevents overlapping runs; `--check-floors` blocks promotion if any upstream source collapses below `spikes/kestra/source_baselines.json`.
- **Sandbox POC & Prefect:** `spikes/kestra/flows/platform_docs_poc.yaml` targets sandbox POC collections only; `spikes/prefect/` is the retired July-2026 head-to-head comparison spike.
- **Google Sheets/Drive:** first-party `plugin-googleworkspace` powers `flows/docs_stats_sheet.yaml` (via `spikes/kestra/docs_stats.py`). See `docs/guides/kestra-setup-walkthrough.md` for bring-up and service-account setup.

## Reference Docs

- `docs/architecture/README.md` - Deterministic AST-extracted architecture evidence (`docs/architecture/generated/`) and extraction guide (`docs/architecture/EXTRACTION.md`)
- `docs/DEPLOYMENT_GUIDE.md` - FastMCP Cloud deployment details
- `docs/VECTOR_DB_REFRESH_GUIDE.md` - Full-corpus refresh runbook, including the batch-size/worker tuning and silent-skip recovery pattern (Pitfall 6)
- `docs/specs/2026-07-22-orchestration-evaluation-design.md` - Orchestration evaluation & Kestra spike design
- `docs/plans/2026-07-22-kestra-spike.md` - Task-by-task Kestra spike implementation plan
- `docs/research/2026-07-22-orchestration-comparison.md` - July-2026 orchestrator comparison + empirical Prefect-vs-Kestra head-to-head
- `docs/retrospectives/2026-07-22-kestra-spike-retrospective.md` - Hands-on assessment, production-readiness checklist, and bugs the spike surfaced
- `docs/guides/kestra-setup-walkthrough.md` - Kestra bring-up, gotchas, and the Google service-account browser flow
- `docs/guides/prefect-setup-walkthrough.md` - Prefect bring-up + comparative limitations (no native Sheets/Drive)
- `spikes/kestra/README.md` / `spikes/prefect/README.md` - How to run each orchestration spike
