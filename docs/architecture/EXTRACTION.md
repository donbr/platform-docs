# Deterministic architecture extraction

Use the TZD extraction/render/check pattern to maintain factual evidence before
writing architecture prose. Extraction requires Python 3.11+ and its standard
library. It does not import application modules, install packages, read `.env`,
contact services, run the pipeline, or call an LLM.

```bash
python3 scripts/document_architecture.py facts  # JSON to stdout; no writes
python3 scripts/document_architecture.py write  # regenerate committed evidence
python3 scripts/document_architecture.py check  # exit 1 for missing/stale artifacts
python3 scripts/document_architecture.py diff --baseline /tmp/previous-inventory.json
python3 -m unittest discover -s tests -p test_document_architecture.py -v
```

`--root /path/to/repository` selects an alternative source root. The fixed input
scope is root Python files, `scripts/**/*.py`, `src/**/*.py`, and `pyproject.toml`.
The `tests/` directory, operational data, external RA framework directories, virtual environments,
and symbolic links are excluded. Syntax errors fail extraction before writing.

## Initial and interim evidence

- [generated/inventory.json](generated/inventory.json) is the machine-readable
  evidence: source hashes, imports, classes, functions and signatures, MCP server
  and tool declarations, embedding/vector constructor arguments, argparse call
  candidates, environment variable name
  expressions, subprocess command candidates, module constants, and dependencies.
- [generated/overview.md](generated/overview.md) renders module counts, MCP tool
  symbols, extraction/source lists, and collection/storage declarations.
- [generated/imports.mmd](generated/imports.mmd) renders direct local import
  candidates as Mermaid. It is not a runtime call graph or a pipeline flow diagram.
- [generated/pipeline.mmd](generated/pipeline.mmd) renders subprocess launch
  candidates and literal script arguments, retaining branch alternatives, flags,
  and unresolved expressions. The same diagram is embedded in the overview.
  Dotted edges do not establish execution order or prove that a command runs.
- [generated/source_scope.md](generated/source_scope.md) compares download lists,
  extraction strategies, uploader inputs, collection defaults, and embedding
  declarations. It flags duplicate source dictionaries and differing values.
  Constructor arguments and module dimension constants stay separate: defaults
  from third-party libraries are not inferred.

There are no timestamps or absolute source paths in generated evidence, so an
unchanged source tree produces byte-identical output. Hashes detect changes even
when signatures stay the same. Review `git diff -- docs/architecture/generated` after
regeneration to identify which modules and declarations need attention. Outputs
are derived artifacts suitable for version control; pipeline state remains
operational output and is not an extraction input.

## Interpretation boundaries

`kind: literal` identifies values parsed with `ast.literal_eval`. Other values
are explicitly labeled `kind: expression` and preserved as Python syntax. No
`eval`, application imports, or expression execution is used.

The extractor records declarations, not runtime truth. Alias bindings are scoped
to modules, functions, and classes. Parameters and local assignments shadow outer
imports, sibling-function imports do not leak, method bodies skip class bindings,
and disagreeing `if` branches invalidate alias resolution. This is conservative
syntactic analysis, not a complete Python name resolver: dynamic registration,
runtime global rebinding, exception/loop control flow, comprehension scopes,
and CLI parser ownership are not proven. Subprocess assignment candidates include
preceding assignments in the same lexical scope, including alternative branches;
they do not resolve control flow, mutations, or all possible commands. Environment
reads cover direct `os.getenv` and `os.environ.get` calls, not indirect data flow.
Source lists may differ across modules: the output preserves each declaration
instead of choosing a canonical list or claiming all downloaded sources are used.
Live collection counts and retrieval quality require separate operational checks.

## Comparing interim evidence

Preserve the previous inventory before changing source or regenerating:

```bash
cp docs/architecture/generated/inventory.json /tmp/previous-inventory.json
# Change source, then compare against a fresh extraction without writing artifacts:
python3 scripts/document_architecture.py diff --baseline /tmp/previous-inventory.json
# Or compare two saved inventories without scanning application source:
python3 scripts/document_architecture.py diff --baseline /tmp/previous-inventory.json --current docs/architecture/generated/inventory.json
```

Comparison requires inventory schema version 2 on both sides. It reports added
and removed module paths, changed declarations, project/dependency changes, and
changes to extraction metadata. Unchanged records are omitted. Line-number-only
changes do not count as declaration changes; a changed source hash without changed
extracted facts is labeled `source_only`. That label can include implementation
changes and does not imply that behavior is unchanged. `diff` exits 0 for a valid
comparison whether or not differences exist; use `check` as the freshness gate.

## Updating the narrative

1. Regenerate the evidence after code changes and review its diff.
2. Use only relevant module records for any agent-assisted explanation. Do not
   send the full repository or downloaded documentation to an LLM by default.
3. Verify inferred behavior against named source symbols; label anything the
   extractor cannot establish. JSON records carry source paths and line numbers.
4. Update the narrative documents selectively and run `check` before committing.

The freshness check covers all five generated artifacts; it does not assert
narrative coverage. Unlike runtime contract extractors, this implementation does
not import MCP servers to obtain runtime JSON Schemas.
