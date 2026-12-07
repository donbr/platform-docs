#!/usr/bin/env python3
"""Extract architecture facts without importing or executing application code.

Inspired by TZD's tzd_diagram.py: extract, render, and compare deterministic
artifacts. All application expressions remain data; none are evaluated.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import sys
import tomllib
from pathlib import Path

OUTPUT = Path("docs/architecture/generated")
REL_PREFIX = "../" * len(OUTPUT.parts)
SOURCE_DIRS = ("scripts", "src")
SKIP_DIRS = {"__pycache__", ".venv", "node_modules"}


def expression(node: ast.AST | None) -> str | None:
    return ast.unparse(node) if node is not None else None


def static_value(node: ast.AST) -> dict:
    """Distinguish literal facts from unresolved Python expressions."""
    try:
        value = ast.literal_eval(node)
        # Reject non-JSON values rather than silently changing their meaning.
        json.dumps(value, allow_nan=False)
        return {"kind": "literal", "value": value}
    except (ValueError, TypeError, SyntaxError):
        return {"kind": "expression", "expression": expression(node)}


def assignment(node: ast.AST) -> tuple[list[str], ast.AST | None]:
    if isinstance(node, ast.Assign):
        return [t.id for t in node.targets if isinstance(t, ast.Name)], node.value
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id], node.value
    return [], None


class LocalBindings(ast.NodeVisitor):
    """Names local to one lexical scope, without entering child scopes."""

    def __init__(self):
        self.names: set[str] = set()

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.names.add(node.id)

    def visit_Import(self, node):
        self.names.update(a.asname or a.name.split(".")[0] for a in node.names)

    def visit_ImportFrom(self, node):
        self.names.update(a.asname or a.name for a in node.names)

    def visit_FunctionDef(self, node):
        self.names.add(node.name)

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_Lambda(self, node):
        pass

    def visit_ExceptHandler(self, node):
        if node.name:
            self.names.add(node.name)
        self.generic_visit(node)

    def visit_Global(self, node):
        # Conservatively suppress resolution of explicit global/nonlocal writes.
        self.names.update(node.names)

    visit_Nonlocal = visit_Global


class ModuleFacts(ast.NodeVisitor):
    def __init__(self, tree: ast.Module):
        self.scope: list[str] = []
        self.aliases: list[tuple[str, dict[str, str | None]]] = [("module", {})]
        self.imports: list[dict] = []
        self.symbols: list[dict] = []
        self.cli: list[dict] = []
        self.environment: list[dict] = []
        self.subprocesses: list[dict] = []
        self.servers: list[dict] = []
        self.configuration_calls: list[dict] = []
        self.bindings: list[tuple[str, str, int, ast.AST]] = []

    def visit_Import(self, node):
        for alias in node.names:
            self.aliases[-1][1][alias.asname or alias.name.split(".")[0]] = (
                alias.name if alias.asname else alias.name.split(".")[0]
            )
            self.imports.append({"module": alias.name, "line": node.lineno})

    def visit_ImportFrom(self, node):
        module = "." * node.level + (node.module or "")
        self.imports.append({"module": module, "line": node.lineno})
        for alias in node.names:
            self.aliases[-1][1][alias.asname or alias.name] = f"{module}.{alias.name}"

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.aliases[-1][1][node.id] = None

    def visit_If(self, node):
        self.visit(node.test)
        before = self.aliases[-1][1].copy()
        for statement in node.body:
            self.visit(statement)
        body = self.aliases[-1][1].copy()
        self.aliases[-1][1].clear()
        self.aliases[-1][1].update(before)
        for statement in node.orelse:
            self.visit(statement)
        other = self.aliases[-1][1].copy()
        merged = {key: body.get(key) if body.get(key) == other.get(key) else None
                  for key in body.keys() | other.keys()}
        self.aliases[-1][1].clear()
        self.aliases[-1][1].update(merged)

    def resolve(self, node: ast.AST) -> str:
        name = expression(node) or ""
        head, dot, tail = name.partition(".")
        in_function = False
        for kind, bindings in reversed(self.aliases):
            if kind == "class" and in_function:
                continue
            in_function = in_function or kind == "function"
            if head in bindings:
                target = bindings[head]
                return target + (dot + tail if dot else "") if target else ""
        return ""

    def location(self, node: ast.AST) -> dict:
        return {"symbol": ".".join(self.scope) or "<module>", "line": node.lineno}

    def visit_ClassDef(self, node: ast.ClassDef):
        self.symbols.append({
            "name": ".".join([*self.scope, node.name]), "kind": "class",
            "line": node.lineno, "bases": [expression(b) for b in node.bases],
            "decorators": [expression(d) for d in node.decorator_list],
        })
        for child in [*node.decorator_list, *node.bases, *node.keywords]:
            self.visit(child)
        self.scope.append(node.name)
        self.aliases.append(("class", {}))
        for child in node.body:
            self.visit(child)
        self.aliases.pop()
        self.scope.pop()
        self.aliases[-1][1][node.name] = None

    def visit_FunctionDef(self, node: ast.FunctionDef | ast.AsyncFunctionDef):
        tools = []
        for decorator in node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            if self.resolve(target) == "__mcp__.tool":
                tools.append(expression(decorator))
        doc = ast.get_docstring(node) or ""
        self.symbols.append({
            "name": ".".join([*self.scope, node.name]),
            "kind": "async_function" if isinstance(node, ast.AsyncFunctionDef) else "function",
            "line": node.lineno, "signature": expression(node.args),
            "returns": expression(node.returns),
            "summary": doc.splitlines()[0] if doc else "",
            "decorators": [expression(d) for d in node.decorator_list],
            "mcp_tools": tools,
        })
        for child in [*node.decorator_list, *node.args.defaults,
                      *(d for d in node.args.kw_defaults if d is not None)]:
            self.visit(child)
        local = LocalBindings()
        for child in node.body:
            local.visit(child)
        parameters = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
        parameters += [p for p in (node.args.vararg, node.args.kwarg) if p]
        bindings = {name: None for name in local.names | {p.arg for p in parameters}}
        self.scope.append(node.name)
        self.aliases.append(("function", bindings))
        for child in node.body:
            self.visit(child)
        self.aliases.pop()
        self.scope.pop()
        self.aliases[-1][1][node.name] = None

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Lambda(self, node: ast.Lambda):
        parameters = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
        parameters += [p for p in (node.args.vararg, node.args.kwarg) if p]
        for default in [*node.args.defaults, *(d for d in node.args.kw_defaults if d is not None)]:
            self.visit(default)
        self.aliases.append(("function", {p.arg: None for p in parameters}))
        self.visit(node.body)
        self.aliases.pop()

    def visit_Assign(self, node: ast.Assign | ast.AnnAssign):
        names, value = assignment(node)
        is_server = isinstance(value, ast.Call) and self.resolve(value.func) == "fastmcp.FastMCP"
        if value is not None:
            for name in names:
                self.bindings.append((".".join(self.scope), name, node.lineno, value))
            self.visit(value)
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        for target in targets:
            self.visit(target)
        if is_server:
            for name in names:
                self.aliases[-1][1][name] = "__mcp__"
            self.servers.append({
                **self.location(node), "objects": names,
                "arguments": [static_value(a) for a in value.args],
                "keywords": {k.arg or "**": static_value(k.value) for k in value.keywords},
            })

    visit_AnnAssign = visit_Assign

    def visit_Call(self, node: ast.Call):
        name = self.resolve(node.func)
        if name in {
            "langchain_openai.OpenAIEmbeddings", "langchain_community.embeddings.FastEmbedEmbeddings",
            "fastembed.TextEmbedding", "qdrant_client.QdrantClient",
            "langchain_qdrant.QdrantVectorStore", "qdrant_client.models.VectorParams",
        }:
            self.configuration_calls.append({
                **self.location(node), "call": name,
                "arguments": [static_value(a) for a in node.args],
                "keywords": {k.arg or "**": static_value(k.value) for k in node.keywords},
            })
        if isinstance(node.func, ast.Attribute) and node.func.attr == "add_argument":
            self.cli.append({
                **self.location(node), "receiver": expression(node.func.value),
                "arguments": [static_value(a) for a in node.args],
                "keywords": {k.arg or "**": static_value(k.value) for k in node.keywords},
            })
        if name in {"os.getenv", "os.environ.get"} and node.args:
            # Record names only: never inspect .env or the process environment.
            self.environment.append({**self.location(node), "name": static_value(node.args[0])})
        if name in {"subprocess.run", "subprocess.Popen", "subprocess.call",
                    "subprocess.check_call", "subprocess.check_output"}:
            command = node.args[0] if node.args else next(
                (k.value for k in node.keywords if k.arg == "args"), None
            )
            candidates = []
            if isinstance(command, ast.Name):
                candidates = [
                    {"line": line, "value": static_value(value)}
                    for scope, binding, line, value in self.bindings
                    if scope == ".".join(self.scope) and binding == command.id and line < node.lineno
                ]
            self.subprocesses.append({
                **self.location(node), "call": name,
                "command": static_value(command) if command is not None else None,
                "assignment_candidates": candidates,
            })
        self.generic_visit(node)


def source_paths(root: Path) -> list[Path]:
    paths = list(root.glob("*.py"))
    for directory in SOURCE_DIRS:
        paths.extend((root / directory).rglob("*.py"))
    return sorted(p for p in paths if not p.is_symlink()
                  and not any(part in SKIP_DIRS for part in p.relative_to(root).parts)
                  and not any(parent.is_symlink() for parent in p.parents if parent != root))


def module_facts(path: Path, root: Path) -> dict:
    raw = path.read_bytes()
    tree = ast.parse(raw, filename=str(path.relative_to(root)))
    facts = ModuleFacts(tree)
    facts.visit(tree)
    constants = {}
    for node in tree.body:
        names, value = assignment(node)
        if value is not None:
            for name in names:
                if name.isupper():
                    constants[name] = {"line": node.lineno, **static_value(value)}
    return {
        "path": path.relative_to(root).as_posix(),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "imports": sorted(facts.imports, key=lambda x: (x["line"], x["module"])),
        "constants": constants, "symbols": facts.symbols,
        "mcp_servers": facts.servers, "cli_arguments": facts.cli,
        "configuration_calls": facts.configuration_calls,
        "environment_reads": facts.environment, "subprocess_calls": facts.subprocesses,
    }


def inventory(root: Path) -> dict:
    project_path = root / "pyproject.toml"
    raw = project_path.read_bytes()
    project = tomllib.loads(raw.decode("utf-8"))
    return {
        "schema_version": 2,
        "extraction": {
            "method": "stdlib ast + tomllib; no application imports or execution",
            "scope": ["*.py", "scripts/**/*.py", "src/**/*.py", "pyproject.toml"],
            "limitations": [
                "Declarations are syntactic; conditional execution and runtime registration are not resolved.",
                "Expressions remain unresolved; subprocess assignment candidates are not a control-flow proof.",
                "add_argument calls are candidates, not verified argparse registrations.",
                "No live collection counts, operational data, environment values, tests/ directory, or framework directories are read.",
            ],
        },
        "project": {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "metadata": {k: project.get("project", {}).get(k) for k in
                         ("name", "version", "description", "requires-python")},
            "dependencies": project.get("project", {}).get("dependencies", []),
            "optional_dependencies": project.get("project", {}).get("optional-dependencies", {}),
            "dependency_groups": project.get("dependency-groups", {}),
            "entrypoints": project.get("project", {}).get("scripts", {}),
        },
        "modules": [module_facts(path, root) for path in source_paths(root)],
    }


def local_edges(modules: list[dict]) -> list[tuple[str, str]]:
    """Resolve direct local imports; no inferred runtime or call graph edges."""
    paths = {m["path"] for m in modules}
    edges = set()
    for module in modules:
        source = module["path"]
        parent = Path(source).parent
        for entry in module["imports"]:
            name = entry["module"]
            if name.startswith("."):
                level = len(name) - len(name.lstrip("."))
                base = parent
                for _ in range(level - 1):
                    base = base.parent
                bases = [base / name.lstrip(".").replace(".", "/")]
            else:
                relative = Path(name.replace(".", "/"))
                bases = [relative, Path("src") / relative, parent / relative]
            for base in bases:
                for target in (str(base) + ".py", (base / "__init__.py").as_posix()):
                    if target in paths and target != source:
                        edges.add((source, target))
    return sorted(edges)


def diagram(data: dict) -> str:
    edges = local_edges(data["modules"])
    paths = sorted({path for edge in edges for path in edge})
    ids = {path: f"m{i}" for i, path in enumerate(paths)}
    lines = ["flowchart LR"]
    lines += [f"    {ids[p]}[{json.dumps(p)}]" for p in paths]
    lines += [f"    {ids[a]} --> {ids[b]}" for a, b in edges]
    return "\n".join(lines) + "\n"


def pipeline_diagram(data: dict) -> str:
    """Diagram syntactic subprocess launches, never inferred execution order."""
    lines = ["flowchart LR"]
    count = 0
    for module in data["modules"]:
        for call in module["subprocess_calls"]:
            origin = f"{module['path']}::{call['symbol']}:{call['line']}"
            lines.append(f"    p{count}[{json.dumps(origin)}]")
            commands = [c["value"] for c in call["assignment_candidates"]]
            if not commands:
                commands = [call["command"]]
            # ast.unparse strings use quotes; JSON literals also parse as Python
            # lists of strings. Only literal .py arguments become target nodes.
            for index, command in enumerate(commands):
                syntax = command.get("expression") if command else None
                if command and command["kind"] == "literal":
                    value = command["value"]
                    syntax = repr(value)
                tree = ast.parse(syntax, mode="eval") if syntax else None
                args = tree.body.elts if tree and isinstance(tree.body, (ast.List, ast.Tuple)) else []
                targets = [n.value for n in args if isinstance(n, ast.Constant)
                           and isinstance(n.value, str) and n.value.endswith(".py")]
                label = syntax or "unresolved command"
                # The complete command is evidence; retain flags and expressions.
                label = label.replace("&", "&amp;").replace('"', "&quot;")
                lines.append(f"    c{count}_{index}[{json.dumps(label)}]")
                lines.append(f'    p{count} -. "command candidate" .-> c{count}_{index}')
                for target_index, target in enumerate(targets):
                    exists = any(m["path"] == target for m in data["modules"])
                    label = target + ("" if exists else " (outside extraction scope or missing)")
                    lines.append(f"    t{count}_{index}_{target_index}[{json.dumps(label)}]")
                    lines.append(f'    c{count}_{index} -. "literal script argument" .-> t{count}_{index}_{target_index}')
            count += 1
    if not count:
        lines.append('    empty["No recognized subprocess declarations"]')
    return "\n".join(lines) + "\n"


def cell(value) -> str:
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(
        ">", "&gt;").replace("|", "&#124;").replace("\n", " ").replace("`", "&#96;")


def display_value(value: dict | None, constants: dict) -> str:
    if value is None:
        return "not declared"
    if value["kind"] == "literal":
        return cell(json.dumps(value["value"], sort_keys=True))
    syntax = value["expression"]
    binding = constants.get(syntax)
    if binding and binding["kind"] == "literal":
        return f"{cell(syntax)} (= {cell(json.dumps(binding['value'], sort_keys=True))})"
    return cell(syntax) + " (unresolved)"


def source_scope(data: dict) -> str:
    lines = ["# Source and embedding scope", "",
             "Generated declarations; no runtime data or collection contents are inspected.", "",
             "## Download and extraction declarations", "",
             "| Module | Declaration | Sources |", "|---|---|---|"]
    declarations = []
    download_sources = set()
    extraction_sources = set()
    for module in data["modules"]:
        for name, value in module["constants"].items():
            if name == "SOURCES" or name in {
                "SOURCES_WITH_URL", "SOURCES_HEADER_ONLY", "SOURCES_MULTI_LEVEL",
                "SOURCES_GROK", "SOURCES_INLINE_PATH", "SITEMAP_SOURCES"}:
                literal = value.get("value")
                names = sorted(literal) if isinstance(literal, (dict, list)) else []
                declarations.append((module["path"], name, value))
                lines.append(f"| [{module['path']}]({REL_PREFIX}{module['path']}) | {name} | "
                             f"{cell(', '.join(names)) if names else display_value(value, {})} |")
                if module["path"] == "scripts/download_llms_raw.py" and name == "SOURCES":
                    download_sources.update(names)
                if module["path"] == "scripts/split_llms_pages.py" and name.startswith("SOURCES_"):
                    extraction_sources.update(names)
    lines += ["", "## Declaration differences", ""]
    warnings = []
    if download_sources and extraction_sources:
        for label, difference in (
            ("Downloaded sources without an extraction strategy", download_sources - extraction_sources),
            ("Extraction strategies without a download declaration", extraction_sources - download_sources),
        ):
            if difference:
                warnings.append(f"{label}: {', '.join(sorted(difference))}.")
    dictionaries = [(p, n, v["value"]) for p, n, v in declarations
                    if n == "SOURCES" and isinstance(v.get("value"), dict)]
    for i, (left, _, values) in enumerate(dictionaries):
        for right, _, other in dictionaries[i + 1:]:
            keys = sorted(k for k in values.keys() | other.keys() if values.get(k) != other.get(k))
            warnings.append(f"Duplicated SOURCES dictionaries: {left} and {right}. "
                            + (f"Different or missing values: {', '.join(keys)}." if keys else "Values match."))
    lines += ["- " + cell(w) for w in warnings] or ["No differences detected among recognized declarations."]
    lines += ["", "Differences describe source declarations, not proof of pipeline failure.", "",
              "## Uploader and server inputs", "",
              "| Module | Page input | Collection default | Embedding CLI choices | Module dimension constant |",
              "|---|---|---|---|---|"]
    for module in data["modules"]:
        constants = module["constants"]
        has_collection_option = any(
            any(a.get("value") == "--collection" for a in option["arguments"])
            for option in module["cli_arguments"]
        )
        if "COLLECTION_NAME" not in constants and not module["mcp_servers"] and not has_collection_option:
            continue
        choices = None
        default_collection = constants.get("COLLECTION_NAME")
        for option in module["cli_arguments"]:
            flags = [a.get("value") for a in option["arguments"]]
            if "--embedding-model" in flags:
                choices = option["keywords"].get("choices")
            if "--collection" in flags:
                default_collection = option["keywords"].get("default")
        lines.append(f"| [{module['path']}]({REL_PREFIX}{module['path']}) | "
                     f"{display_value(constants.get('PAGES_DIR'), constants)} | "
                     f"{display_value(default_collection, constants)} | {display_value(choices, constants)} | "
                     f"{display_value(constants.get('EMBEDDING_DIMENSION'), constants)} |")
    lines += ["", "## Embedding constructor declarations", "",
              "| Module / symbol | Constructor | Model | Dimensions argument | Module dimension constant |",
              "|---|---|---|---|---|"]
    for module in data["modules"]:
        for call in module["configuration_calls"]:
            if call["call"].rsplit(".", 1)[-1] not in {
                "OpenAIEmbeddings", "FastEmbedEmbeddings", "TextEmbedding"}:
                continue
            keywords = call["keywords"]
            lines.append(f"| [{module['path']}]({REL_PREFIX}{module['path']}) / {cell(call['symbol'])} | "
                         f"{cell(call['call'])} | {display_value(keywords.get('model', keywords.get('model_name')), module['constants'])} | "
                         f"{display_value(keywords.get('dimensions'), module['constants'])} | "
                         f"{display_value(module['constants'].get('EMBEDDING_DIMENSION'), module['constants'])} |")
    lines += ["", "Constructor defaults and model dimensions are not inferred from library knowledge.",
              "Module constants are separate evidence and are not assumed to govern every constructor.", ""]
    return "\n".join(lines)


def without_locations(value):
    if isinstance(value, dict):
        return {k: without_locations(v) for k, v in value.items() if k not in {"line", "sha256"}}
    if isinstance(value, list):
        return [without_locations(v) for v in value]
    return value


def section_changes(before, after) -> dict:
    """Keep only changed keys or records; do not repeat unchanged interfaces."""
    if isinstance(before, dict) and isinstance(after, dict):
        return {key: {"before": before.get(key), "after": after.get(key)}
                for key in sorted(before.keys() | after.keys()) if before.get(key) != after.get(key)}
    if isinstance(before, list) and isinstance(after, list):
        return {"removed": [v for v in before if v not in after],
                "added": [v for v in after if v not in before],
                "order_changed": before != after and sorted(map(repr, before)) == sorted(map(repr, after))}
    return {"before": before, "after": after}


def compare_inventories(before: dict, after: dict) -> dict:
    """Compact changes: omit unchanged modules and source-location-only noise."""
    for data in (before, after):
        if (not isinstance(data, dict) or data.get("schema_version") != 2
                or not isinstance(data.get("modules"), list) or not isinstance(data.get("project"), dict)
                or any(not isinstance(m, dict) or not isinstance(m.get("path"), str)
                       for m in data["modules"])):
            raise ValueError("Comparison requires two schema_version 2 inventory objects.")
    old = {m["path"]: m for m in before["modules"]}
    new = {m["path"]: m for m in after["modules"]}
    changed = []
    for path in sorted(old.keys() & new.keys()):
        left, right = without_locations(old[path]), without_locations(new[path])
        sections = {}
        for name in sorted(left.keys() | right.keys()):
            if left.get(name) != right.get(name):
                sections[name] = section_changes(left.get(name), right.get(name))
        if sections or old[path].get("sha256") != new[path].get("sha256"):
            changed.append({"path": path, "source_only": not bool(sections), "sections": sections})
    project_changed = without_locations(before["project"]) != without_locations(after["project"])
    return {
        "added_modules": sorted(new.keys() - old.keys()),
        "removed_modules": sorted(old.keys() - new.keys()), "changed_modules": changed,
        "project_changes": section_changes(without_locations(before["project"]),
                                           without_locations(after["project"])) if project_changed else None,
        "extraction_changed": before.get("extraction") != after.get("extraction"),
    }


def overview(data: dict) -> str:
    lines = ["# Extracted architecture facts", "",
             "Generated by `python3 scripts/document_architecture.py write`. Do not edit.", "",
             "Source declarations only; expressions and conditional branches are not executed.",
             "See `inventory.json` for signatures, imports, CLI options, environment names,",
             "subprocess command candidates, source URLs, extraction lists, and embedding settings.", "",
             "## Modules", "", "| Source | Symbols | MCP tools | CLI candidates |",
             "|---|---:|---|---:|"]
    for module in data["modules"]:
        tools = [s["name"] for s in module["symbols"] if s.get("mcp_tools")]
        path = module["path"]
        lines.append(f"| [{path}]({REL_PREFIX}{path}) | {len(module['symbols'])} | "
                     f"{', '.join(tools)} | {len(module['cli_arguments'])} |")
    lines += ["", "## Direct local imports", "", "```mermaid", diagram(data).rstrip(), "```", "",
              "## Subprocess launch candidates", "",
              "Dotted edges show command candidates and literal script arguments, not execution order.", "",
              "```mermaid", pipeline_diagram(data).rstrip(), "```", "",
              "[Source and embedding scope, including declaration differences](source_scope.md)", "",
              "## Extraction scope and storage declarations", "",
              "These are independent declarations, not proof that all downloaded sources are processed.", ""]
    for module in data["modules"]:
        constants = {k: v for k, v in module["constants"].items()
                     if k.startswith("SOURCE") or k in {
                         "COLLECTION_NAME", "EMBEDDING_DIMENSION", "PAGES_DIR", "RAW_DIR", "OUTPUT_DIR"}}
        if constants:
            lines += [f"### {module['path']}", "", "```json",
                      json.dumps(constants, indent=2, sort_keys=True), "```", ""]
    return "\n".join(lines).rstrip() + "\n"


def render(root: Path) -> dict[str, str]:
    data = inventory(root)
    return {
        "inventory.json": json.dumps(data, indent=2, sort_keys=True, allow_nan=False) + "\n",
        "overview.md": overview(data),
        "imports.mmd": diagram(data),
        "pipeline.mmd": pipeline_diagram(data),
        "source_scope.md": source_scope(data),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["facts", "write", "check", "diff"])
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent.parent)
    parser.add_argument("--baseline", type=Path, help="previous inventory JSON for diff")
    parser.add_argument("--current", type=Path, help="compare saved JSON instead of extracting working source")
    args = parser.parse_args(argv)
    if args.mode == "diff" and args.baseline is None:
        parser.error("diff requires --baseline INVENTORY.json")
    if args.mode != "diff" and (args.baseline or args.current):
        parser.error("--baseline and --current are only supported with diff")
    root = args.root.resolve()
    try:
        if args.mode == "diff":
            before = json.loads(args.baseline.read_text(encoding="utf-8"))
            after = json.loads(args.current.read_text(encoding="utf-8")) if args.current else inventory(root)
            print(json.dumps(compare_inventories(before, after), indent=2, sort_keys=True))
            return 0
        if args.mode == "facts":
            print(json.dumps(inventory(root), indent=2, sort_keys=True, allow_nan=False))
            return 0
        artifacts = render(root)
    except (OSError, SyntaxError, ValueError) as exc:
        print(f"Extraction failed: {exc}", file=sys.stderr)
        return 1
    stale = []
    for name, content in artifacts.items():
        path = root / OUTPUT / name
        if args.mode == "write":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8", newline="\n")
            print(f"wrote {path.relative_to(root)}")
        elif not path.exists() or path.read_bytes() != content.encode("utf-8"):
            stale.append(str(path.relative_to(root)))
    if stale:
        print("Missing or stale: " + ", ".join(stale), file=sys.stderr)
        print("Regenerate with: python3 scripts/document_architecture.py write", file=sys.stderr)
        return 1
    if args.mode == "check":
        print("Architecture artifacts match source.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
