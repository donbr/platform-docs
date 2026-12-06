# Architecture Evidence

Deterministic, AST-extracted architecture facts for `platform-docs`.

- [generated/overview.md](generated/overview.md) — Module counts, MCP server/tool symbols, source lists, and collection/storage declarations
- [generated/source_scope.md](generated/source_scope.md) — Cross-check of download lists, split strategies, uploader inputs, collection defaults, and embedding declarations
- [generated/imports.mmd](generated/imports.mmd) — Direct local import Mermaid diagram
- [generated/pipeline.mmd](generated/pipeline.mmd) — Subprocess launch candidates Mermaid diagram
- [generated/inventory.json](generated/inventory.json) — Full machine-readable AST inventory
- [EXTRACTION.md](EXTRACTION.md) — Regeneration, diffing, and CI freshness-check guide

Regenerate after modifying `src/**/*.py`, `scripts/**/*.py`, `run_http_server.py`, or `pyproject.toml`:

```bash
python3 scripts/document_architecture.py write
python3 scripts/document_architecture.py check
```
