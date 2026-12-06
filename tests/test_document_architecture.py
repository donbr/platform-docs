"""Offline contract tests for the stdlib-only architecture extractor."""

import importlib.util
import copy
import json
from pathlib import Path
import tempfile
import unittest


SPEC = importlib.util.spec_from_file_location(
    "architecture_extractor", Path(__file__).resolve().parents[1] / "scripts/document_architecture.py"
)
extractor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(extractor)


class ArchitectureExtractionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "pyproject.toml").write_text(
            '[project]\nname = "fixture"\nversion = "1.0"\ndependencies = ["fastmcp"]\n',
            encoding="utf-8",
        )

    def source(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_never_imports_application_and_labels_expressions(self):
        path = self.source("app.py", '''
from missing_package import explode
raise RuntimeError("application must never run")
SOURCES = {"Example": ("https://example.org/llms.txt", "https://example.org/full.txt")}
PAGES_DIR = explode()
''')
        facts = extractor.module_facts(path, self.root)
        self.assertEqual(facts["constants"]["SOURCES"]["kind"], "literal")
        self.assertEqual(facts["constants"]["PAGES_DIR"]["kind"], "expression")
        self.assertEqual(facts["constants"]["PAGES_DIR"]["expression"], "explode()")

    def test_mcp_aliases_async_signatures_and_nested_symbols(self):
        path = self.source("server.py", '''
from fastmcp import FastMCP as Server
mcp = Server("fixture")
@mcp.tool(name="lookup")
async def search(query: str, *, k: int = 5) -> str:
    """Search documentation."""
    return query
class Store:
    def load(self):
        return None
''')
        facts = extractor.module_facts(path, self.root)
        self.assertEqual(facts["mcp_servers"][0]["arguments"][0]["value"], "fixture")
        search = facts["symbols"][0]
        self.assertEqual(search["kind"], "async_function")
        self.assertIn("k: int=5", search["signature"])
        self.assertEqual(search["mcp_tools"], ["mcp.tool(name='lookup')"])
        self.assertEqual(facts["symbols"][-1]["name"], "Store.load")

    def test_cli_environment_and_branch_command_candidates(self):
        path = self.source("cli.py", '''
import os as operating
import subprocess as process
def main(full=False):
    parser.add_argument("--collection", default=COLLECTION)
    key = operating.getenv("API_KEY")
    if full:
        cmd = [PYTHON, "scripts/download.py"]
    else:
        cmd = [PYTHON, "scripts/download.py", "--check-only"]
    process.run(cmd)
''')
        facts = extractor.module_facts(path, self.root)
        self.assertEqual(facts["cli_arguments"][0]["arguments"][0]["value"], "--collection")
        self.assertEqual(facts["cli_arguments"][0]["keywords"]["default"]["kind"], "expression")
        self.assertEqual(facts["environment_reads"][0]["name"]["value"], "API_KEY")
        command = facts["subprocess_calls"][0]
        self.assertEqual(command["symbol"], "main")
        self.assertEqual(len(command["assignment_candidates"]), 2)

    def test_scope_excludes_runtime_data_tests_and_framework(self):
        self.source("app.py", "VALUE = 1\n")
        self.source("scripts/task.py", "VALUE = 2\n")
        self.source("src/package/__init__.py", "VALUE = 3\n")
        for name in ("tests/test_app.py", "ra_agents/agent.py", "data/private.py",
                     "scripts/__pycache__/cache.py"):
            self.source(name, "this is invalid Python !!!")
        external = self.root / "external"
        external.mkdir()
        (external / "bad.py").write_text("invalid Python !!!", encoding="utf-8")
        (self.root / "scripts/linked").symlink_to(external, target_is_directory=True)
        (self.root / "linked.py").symlink_to(external / "bad.py")
        self.assertEqual([p.relative_to(self.root).as_posix() for p in extractor.source_paths(self.root)],
                         ["app.py", "scripts/task.py", "src/package/__init__.py"])

    def test_relative_and_script_local_import_edges(self):
        self.source("scripts/task.py", "from helper import work\n")
        self.source("scripts/helper.py", "def work(): pass\n")
        self.source("src/pkg/a.py", "from .b import work\n")
        self.source("src/pkg/b.py", "def work(): pass\n")
        edges = extractor.local_edges(extractor.inventory(self.root)["modules"])
        self.assertEqual(edges, [("scripts/task.py", "scripts/helper.py"),
                                 ("src/pkg/a.py", "src/pkg/b.py")])

    def test_embedding_and_vector_configuration_remain_static(self):
        path = self.source("embedding.py", '''
from langchain_openai import OpenAIEmbeddings as Embeddings
def get_embeddings():
    return Embeddings(model="text-embedding-3-small", dimensions=1536, api_key=secret)
''')
        config = extractor.module_facts(path, self.root)["configuration_calls"][0]
        self.assertEqual(config["call"], "langchain_openai.OpenAIEmbeddings")
        self.assertEqual(config["keywords"]["dimensions"]["value"], 1536)
        self.assertEqual(config["keywords"]["api_key"], {"kind": "expression", "expression": "secret"})

    def test_aliases_are_local_and_parameters_and_assignments_shadow_imports(self):
        path = self.source("aliases.py", '''
import os
def first():
    import fake as os
    os.getenv("FAKE")
def second():
    os.getenv("REAL")
def parameter(os):
    os.getenv("PARAMETER")
def local():
    os.getenv("UNBOUND_LOCAL")
    os = object()
os = object()
os.getenv("REBOUND")
''')
        reads = extractor.module_facts(path, self.root)["environment_reads"]
        self.assertEqual([r["name"]["value"] for r in reads], ["REAL"])

    def test_class_scope_does_not_leak_into_methods_and_lambda_shadows(self):
        path = self.source("classes.py", '''
import os
class Store:
    import fake as os
    value = os.getenv("FAKE_CLASS")
    def load(self):
        return os.getenv("REAL_METHOD")
callback = lambda os: os.getenv("FAKE_LAMBDA")
''')
        reads = extractor.module_facts(path, self.root)["environment_reads"]
        self.assertEqual([r["name"]["value"] for r in reads], ["REAL_METHOD"])

    def test_rebound_mcp_objects_and_conflicting_branches_are_not_resolved(self):
        path = self.source("shadow.py", '''
from fastmcp import FastMCP
import os
mcp = FastMCP("original")
mcp = object()
@mcp.tool()
def ordinary(): pass
if condition:
    import fake as os
os.getenv("AMBIGUOUS")
''')
        facts = extractor.module_facts(path, self.root)
        self.assertFalse(facts["symbols"][0]["mcp_tools"])
        self.assertFalse(facts["environment_reads"])

    def test_pipeline_preserves_branch_commands_and_unresolved_launches(self):
        self.source("scripts/launch.py", '''
import subprocess
def main(full):
    if full:
        cmd = [PYTHON, "scripts/download.py"]
    else:
        cmd = [PYTHON, "scripts/download.py", "--check-only"]
    subprocess.run(cmd)
    subprocess.run(dynamic_command())
''')
        self.source("scripts/download.py", "raise RuntimeError('never run')\n")
        result = extractor.pipeline_diagram(extractor.inventory(self.root))
        self.assertIn("--check-only", result)
        self.assertIn("dynamic_command()", result)
        self.assertIn("command candidate", result)
        self.assertIn("literal script argument", result)
        self.assertNotIn("execution order", result)

    def test_source_scope_flags_missing_strategies_and_url_disagreement(self):
        self.source("scripts/download_llms_raw.py", 'SOURCES = {"A": ["https://a"], "B": ["https://b"]}\n')
        self.source("scripts/config.py", 'SOURCES = {"A": ["https://different"], "B": ["https://b"]}\n')
        self.source("scripts/split_llms_pages.py", 'SOURCES_WITH_URL = ["A"]\n')
        self.source("scripts/upload_to_qdrant.py", '''
COLLECTION_NAME = "openai"
PAGES_DIR = ROOT / "pages"
parser.add_argument("--collection", default=COLLECTION_NAME)
parser.add_argument("--embedding-model", choices=["openai", "fastembed"])
''')
        report = extractor.source_scope(extractor.inventory(self.root))
        self.assertIn("without an extraction strategy: B", report)
        self.assertIn("Different or missing values: A", report)
        self.assertIn('COLLECTION_NAME (= "openai")', report)
        self.assertIn("ROOT / 'pages' (unresolved)", report)
        self.assertIn('"fastembed"', report)

    def test_compact_diff_separates_source_only_and_interface_changes(self):
        self.source("app.py", "VALUE = 1\ndef lookup(query: str): pass\n")
        before = extractor.inventory(self.root)
        self.source("app.py", "# a comment\nVALUE = 1\ndef lookup(query: str): pass\n")
        after = extractor.inventory(self.root)
        report = extractor.compare_inventories(before, after)
        self.assertTrue(report["changed_modules"][0]["source_only"])
        self.source("app.py", "VALUE = 2\ndef lookup(query: str, k=5): pass\n")
        self.source("new.py", "")
        report = extractor.compare_inventories(before, extractor.inventory(self.root))
        self.assertEqual(report["added_modules"], ["new.py"])
        change = report["changed_modules"][0]
        self.assertEqual(set(change["sections"]), {"constants", "symbols"})
        self.assertFalse(change["source_only"])
        self.assertEqual(change["sections"]["constants"]["VALUE"]["after"]["value"], 2)
        self.assertNotIn("line", change["sections"]["symbols"]["added"][0])

    def test_diff_cli_compares_saved_files_without_reading_source(self):
        before = extractor.inventory(self.root)
        after = copy.deepcopy(before)
        after["project"]["metadata"]["version"] = "2.0"
        baseline = self.source("before.json", json.dumps(before))
        current = self.source("after.json", json.dumps(after))
        self.assertEqual(extractor.main(["diff", "--baseline", str(baseline),
                                        "--current", str(current), "--root", str(self.root / "absent")]), 0)
        with self.assertRaises(ValueError):
            extractor.compare_inventories({"schema_version": 1}, after)

    def test_determinism_and_check_detects_source_and_project_drift(self):
        path = self.source("app.py", "VALUE = 1\n")
        first = extractor.render(self.root)
        self.assertEqual(first, extractor.render(self.root))
        self.assertEqual(extractor.main(["write", "--root", str(self.root)]), 0)
        before = {p: p.read_bytes() for p in (self.root / extractor.OUTPUT).iterdir()}
        self.assertEqual(extractor.main(["check", "--root", str(self.root)]), 0)
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        path.write_text("VALUE = 2\n", encoding="utf-8")
        self.assertEqual(extractor.main(["check", "--root", str(self.root)]), 1)
        extractor.main(["write", "--root", str(self.root)])
        (self.root / "pyproject.toml").write_text('[project]\nname = "changed"\n', encoding="utf-8")
        self.assertEqual(extractor.main(["check", "--root", str(self.root)]), 1)
        self.assertEqual(before.keys(), {p for p in (self.root / extractor.OUTPUT).iterdir()})

    def test_invalid_source_fails_before_artifacts_are_written(self):
        self.source("broken.py", "def broken(:\n")
        self.assertEqual(extractor.main(["write", "--root", str(self.root)]), 1)
        self.assertFalse((self.root / extractor.OUTPUT).exists())

    def test_committed_artifacts_match_working_source(self):
        root = Path(__file__).resolve().parents[1]
        for name, content in extractor.render(root).items():
            self.assertEqual((root / extractor.OUTPUT / name).read_bytes(), content.encode("utf-8"))

    def test_generated_markdown_links_resolve_and_grok_not_flagged(self):
        import re
        root = Path(__file__).resolve().parents[1]
        out_dir = root / extractor.OUTPUT
        for md_name in ("overview.md", "source_scope.md"):
            text = (out_dir / md_name).read_text(encoding="utf-8")
            links = re.findall(r"\[[^\]]+\]\(([^)]+)\)", text)
            self.assertTrue(links, f"expected links in {md_name}")
            for target in links:
                resolved = (out_dir / target).resolve()
                self.assertTrue(resolved.exists(), f"broken link in {md_name}: {target} -> {resolved}")
        scope_text = (out_dir / "source_scope.md").read_text(encoding="utf-8")
        self.assertIn("SOURCES_GROK", scope_text)
        self.assertNotIn("Downloaded sources without an extraction strategy: Grok", scope_text)


if __name__ == "__main__":
    unittest.main()
