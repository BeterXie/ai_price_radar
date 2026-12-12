import json

import pytest

from app.services.relay_benchmark import PELICAN_MAX_HTML_BYTES, extract_pelican_html
from app.services.relay_probe_metrics import ProbeStream, completion_text, output_truncated


@pytest.mark.parametrize("raw,expected_prefix", [
    ("<!doctype html><html><body><svg><circle r='5'/></svg></body></html>", "<!doctype html>"),
    ("```html\n<!DOCTYPE html><html><body><svg><rect/></svg></body></html>\n```", "<!DOCTYPE html>"),
    ("Here is your drawing:\n<svg viewBox='0 0 100 100'><circle r='10'/></svg>\nEnjoy!", "<svg"),
    ("İ: <svg viewBox='0 0 100 100'><circle r='10'/></svg>", "<svg"),
    ("<html><body><svg><g/></svg></body></html> trailing text", "<html>"),
])
def test_extract_pelican_html_accepts_valid_html_and_svg(raw, expected_prefix):
    html, err = extract_pelican_html(raw)
    assert err is None
    assert html is not None and html.startswith(expected_prefix)
    assert "trailing text" not in html and "Enjoy!" not in html


def test_extract_pelican_html_preserves_scripts_in_doctype_html_without_html_tag():
    raw = "<!doctype html><body><svg><circle r='5'/></svg><script>requestAnimationFrame(()=>{})</script></body>"
    html, err = extract_pelican_html(raw)
    assert err is None and html is not None
    assert "<script>requestAnimationFrame(()=>{})</script>" in html


@pytest.mark.parametrize("raw,truncated,expected_error", [
    ("", False, "empty_output"),
    ("   \n\t ", False, "empty_output"),
    ("Sure! Here is a description of a pelican riding a bicycle.", False, "no_html"),
    ("<!doctype html>", False, "no_html"),
    ("<html></html>", False, "no_html"),
    ("<svg viewBox='0 0 100 100'>", False, "no_html"),
    ("<svg></svg>", False, "no_html"),
    ("<!doctype html><html><body><svg><circle/></svg></body></html>", True, "max_tokens"),
    ("\ud800<svg><circle/></svg>", False, "invalid_encoding"),
])
def test_extract_pelican_html_rejects_invalid_outputs(raw, truncated, expected_error):
    html, err = extract_pelican_html(raw, truncated=truncated)
    assert html is None and err == expected_error


def test_extract_pelican_html_rejects_oversized_output():
    huge = "<!doctype html><html><body><svg>" + "a" * (PELICAN_MAX_HTML_BYTES + 1) + "</svg></body></html>"
    html, err = extract_pelican_html(huge)
    assert html is None and err == "too_large"


@pytest.mark.parametrize(("protocol", "payload"), [
    ("openai", {"choices": [{"message": {"content": "OK"}, "finish_reason": "length"}]}),
    ("anthropic", {"content": [{"type": "thinking", "thinking": "plan"}, {"type": "text", "text": "OK"}], "stop_reason": "max_tokens"}),
    ("gemini", {"candidates": [{"content": {"parts": [{"text": "plan", "thought": True}, {"text": "OK"}]}, "finishReason": "MAX_TOKENS"}]}),
])
def test_json_extracts_only_final_text_and_tracks_truncation(protocol, payload):
    assert completion_text(protocol, payload) == "OK"
    assert output_truncated(protocol, payload)


def test_stream_respects_custom_max_answer_chars_and_excludes_reasoning():
    short = ProbeStream("openai", 0)
    for delta in ({"reasoning_content": "hidden"}, {"content": "O"}, {"content": "K"}):
        short.feed(b"data: " + json.dumps({"choices": [{"delta": delta}]}).encode() + b"\n\n")
    short.feed(b"data: [DONE]\n\n")
    assert short.healthy and short.answer == "OK"
    short.feed(b'data: {"choices":[{"delta":{"content":"' + b"x" * 600 + b'"}}]}\n\n')
    assert len(short.answer) == 512 and short.answer_truncated

    pelican = ProbeStream("openai", 0, max_answer_chars=4096)
    chunk = "<svg>" + "a" * 1000 + "</svg>"
    pelican.feed(b"data: " + json.dumps({"choices": [{"delta": {"content": chunk}}]}).encode() + b"\n\n")
    pelican.feed(b"data: [DONE]\n\n")
    assert pelican.healthy and not pelican.answer_truncated and pelican.answer == chunk
