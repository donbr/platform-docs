"""Unit tests for DeepEval (inline-path) and ConfidentAI (source-first URL) split strategies."""
import json
import sys
from pathlib import Path

SCRIPTS_DIR = str(Path(__file__).resolve().parents[1] / "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

import split_llms_pages as sp

DEEPEVAL_FIXTURE = (
    "# Agentic Red Teaming (/docs/agentic-red-teaming)\n\n"
    "DeepEval supports red teaming LLM agents with customizable vulnerabilities and attacks. "
    "Use this guide to configure targets, define custom attack strategies, and inspect pass rates "
    "across multi-turn conversations.\n\n"
    "```python\n"
    "# Fake header inside code (/docs/should-not-split)\n"
    "from deepeval.red_teaming import RedTeamer\n"
    "```\n\n"
    "# Tiny Stub (/docs/stub)\n\n"
    "Short.\n\n"
    "# G-Eval Metric (/docs/metrics-llm-evals)\n\n"
    "G-Eval is a framework that uses LLM-as-a-judge with chain-of-thoughts to evaluate LLM outputs "
    "based on any custom criteria you define in natural language. You can pass evaluation steps "
    "or let DeepEval generate them automatically from your criteria.\n"
)

CONFIDENT_FIXTURE = (
    "# Confident AI Documentation\n\n"
    "> Enterprise AI quality platform.\n\n"
    "Source: https://www.confident-ai.com/docs\n\n"
    "# Introduction\n\n"
    "Confident AI is an AI quality platform built for teams to standardize LLM evaluation, "
    "tracing, prompt management, and dataset curation across staging and production.\n\n"
    "---\n\n"
    "Source: https://www.confident-ai.com/docs/llm-evaluation/quickstart\n\n"
    "# LLM Evaluation Quickstart\n\n"
    "Run your first code-driven evaluation with DeepEval and log results directly to Confident AI. "
    "Install deepeval, login with your API key, define test cases, and inspect regression diffs.\n"
    "```python\n"
    "# Source: https://example.com/not-a-page\n"
    "from deepeval import evaluate\n"
    "```\n"
)


def test_deepeval_inline_path_extracts_title_url_and_ignores_code_comments():
    pages = sp.split_with_inline_path_pattern(DEEPEVAL_FIXTURE, "https://deepeval.com")
    assert [p["title"] for p in pages] == ["Agentic Red Teaming", "Tiny Stub", "G-Eval Metric"]
    assert pages[0]["source_url"] == "https://deepeval.com/docs/agentic-red-teaming"
    assert pages[2]["source_url"] == "https://deepeval.com/docs/metrics-llm-evals"
    assert "### Fake header inside code" in pages[0]["content"]


def test_deepeval_process_source_drops_stubs_and_writes_manifest(tmp_path, monkeypatch):
    raw = tmp_path / "raw"
    out = tmp_path / "pages"
    (raw / "DeepEval").mkdir(parents=True)
    (raw / "DeepEval" / "llms-full.txt").write_text(DEEPEVAL_FIXTURE, encoding="utf-8")
    monkeypatch.setattr(sp, "RAW_DIR", raw)
    monkeypatch.setattr(sp, "OUTPUT_DIR", out)

    result = sp.process_source("DeepEval", inline_path_base_url="https://deepeval.com")
    assert result["status"] == "success"
    assert result["page_count"] == 2
    assert result["pages_dropped"] == 1
    manifest = json.loads((out / "DeepEval" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["pattern_type"] == "inline_path"
    assert [p["source_url"] for p in manifest["pages"]] == [
        "https://deepeval.com/docs/agentic-red-teaming",
        "https://deepeval.com/docs/metrics-llm-evals",
    ]


def test_confident_source_first_extracts_title_url_and_strips_hr_divider():
    pages = sp.split_with_url_pattern(CONFIDENT_FIXTURE)
    assert [p["title"] for p in pages] == ["Introduction", "LLM Evaluation Quickstart"]
    assert [p["source_url"] for p in pages] == [
        "https://www.confident-ai.com/docs",
        "https://www.confident-ai.com/docs/llm-evaluation/quickstart",
    ]
    assert not pages[0]["content"].endswith("---")
    assert "### Source: https://example.com/not-a-page" in pages[1]["content"]
