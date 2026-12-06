"""Regression tests for CommonMark fenced code-block handling in split_llms_pages."""
import sys
from pathlib import Path

SCRIPTS_DIR = str(Path(__file__).resolve().parents[1] / "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

from split_llms_pages import neutralize_code_block_headers, split_with_header_pattern


def test_neutralizes_hash_comments_inside_standard_fence():
    text = (
        "# Real Page 1\n"
        "Intro text.\n"
        "```python\n"
        "# python comment\n"
        "x = 1\n"
        "```\n"
        "# Real Page 2\n"
        "Body 2.\n"
    )
    pages = split_with_header_pattern(text)
    assert [p["title"] for p in pages] == ["Real Page 1", "Real Page 2"]
    assert "### python comment" in pages[0]["content"]


def test_nested_four_backtick_fence_does_not_invert_subsequent_headers():
    text = (
        "# Page One\n"
        "````md\n"
        "```js\n"
        "# comment inside nested fence\n"
        "```\n"
        "````\n"
        "# Page Two\n"
        "Content for page two.\n"
        "# Page Three\n"
        "Content for page three.\n"
    )
    pages = split_with_header_pattern(text)
    assert [p["title"] for p in pages] == ["Page One", "Page Two", "Page Three"]


def test_inline_triple_backticks_do_not_open_fence():
    text = (
        "# Page One\n"
        "Use ```inline code``` in prose.\n"
        "```bash\n"
        "# shell comment\n"
        "echo hi\n"
        "```\n"
        "# Page Two\n"
        "Second page body.\n"
    )
    pages = split_with_header_pattern(text)
    assert [p["title"] for p in pages] == ["Page One", "Page Two"]
    assert "### shell comment" in pages[0]["content"]


def test_tilde_fences_neutralize_headers():
    text = (
        "# Page One\n"
        "~~~python\n"
        "# tilde comment\n"
        "~~~\n"
        "# Page Two\n"
        "Body.\n"
    )
    result = neutralize_code_block_headers(text)
    assert "### tilde comment" in result
    pages = split_with_header_pattern(text)
    assert [p["title"] for p in pages] == ["Page One", "Page Two"]


def test_four_space_indented_fence_is_not_treated_as_code_fence():
    text = "# Page One\n\n    ~~~\n\n# Page Two\nBody\n"
    pages = split_with_header_pattern(text)
    assert [p["title"] for p in pages] == ["Page One", "Page Two"]
    assert pages[1]["content"] == "Body"

