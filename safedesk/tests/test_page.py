"""Tests for the SafeDesk page: plain text only, nothing inline, and the demo labels are there."""

import re
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "static"
PAGE = (STATIC / "index.html").read_text(encoding="utf-8")
SCRIPT = (STATIC / "app.js").read_text(encoding="utf-8")


def test_the_script_never_puts_text_in_as_html():
    for forbidden in ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "new Function"]:
        assert forbidden not in SCRIPT, f"app.js uses {forbidden}"
    assert "textContent" in SCRIPT


def test_the_page_has_no_inline_script_or_handlers_so_the_strict_policy_holds():
    assert re.findall(r"<script(?![^>]*\bsrc=)", PAGE) == []
    assert re.search(r"\son\w+\s*=", PAGE) is None
    assert re.search(r"\sstyle\s*=", PAGE) is None
    assert "http://" not in PAGE and "https://" not in PAGE  # nothing is loaded from outside


def test_the_dropdown_is_labelled_demo_only():
    assert "demo only, a real product would use login" in PAGE


def test_the_page_says_that_sending_is_simulated():
    assert "sending is simulated, no real email is ever sent" in PAGE


def test_the_three_example_buttons_and_the_three_areas_exist():
    for element_id in ["ex-normal", "ex-discount", "ex-attack", "chat", "cards", "log"]:
        assert f'id="{element_id}"' in PAGE
