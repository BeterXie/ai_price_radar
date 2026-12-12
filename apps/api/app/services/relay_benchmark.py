"""Fixed benchmark prompts for relay cache probing and Pelican SVG drawing."""
from __future__ import annotations

import re

BENCHMARK_VERSION = "cache-v2"
CACHE_BENCHMARK_VERSIONS = (BENCHMARK_VERSION, "candy-cache-v1")
MIN_CACHE_INPUT_TOKENS = 1024

# Stable neutral context, long enough to exercise caching on common models.
# Actual reported input and cache reads are still required; length alone is
# never evidence of a hit. No timestamps or previous answers.
CACHE_PREFIX = (
    "以下档案只用于重复输入的缓存测试，与最后指令无关。忽略档案，只按最后一行要求回复。\n<reference>\n"
    + "\n".join(
        f"Record {index:03d}: amber birch cedar delta ember fern granite harbor ivory juniper kelp linen maple nectar oak pine quartz river silver tulip umber violet willow zinc."
        for index in range(128)
    )
    + "\n</reference>\n"
)
SHORT_PROBE_PROMPT = "只回复 OK，不要解释。"
BENCHMARK_PROMPT = CACHE_PREFIX + SHORT_PROBE_PROMPT

# Pelican 2D SVG animation test, aligned with sub2api's delivery contract.
PELICAN_BENCHMARK_VERSION = "pelican-svg-v1"
PELICAN_PROMPT = "创建一个 HTML，内容是 SVG 绘制一个鹈鹕骑自行车的 2D 动画，你不需要任何测试"
PELICAN_DELIVERY_CONTRACT = "所有账号使用相同交付约定：直接返回独立 HTML，不使用 Markdown 代码块或外部依赖。只输出 HTML，不要解释。"
PELICAN_FULL_PROMPT = f"{PELICAN_PROMPT}\n\n{PELICAN_DELIVERY_CONTRACT}"
PELICAN_MAX_HTML_BYTES = 512 * 1024

# Avoid `\s*` before the lazy group to prevent quadratic backtracking on unclosed fences.
_PELICAN_FENCE_RE = re.compile(r"```(?:html|xml|svg)?([\s\S]*?)```", re.IGNORECASE)
_PELICAN_START_RE = re.compile(r"<(?:!doctype\s+html|html|svg)(?=[\s>])", re.IGNORECASE)
_PELICAN_HTML_END_RE = re.compile(r"</html>", re.IGNORECASE)
_PELICAN_SVG_END_RE = re.compile(r"</svg>", re.IGNORECASE)
_PELICAN_BARE_SVG_RE = re.compile(r"^<svg(?=[\s>])", re.IGNORECASE)
_PELICAN_DRAWABLE_RE = re.compile(r"<(?:svg|canvas|script)(?=[\s>])", re.IGNORECASE)
_PELICAN_SVG_INNER_RE = re.compile(r"<(?:path|circle|ellipse|rect|line|polygon|polyline|g|use|text|animate|animateTransform|defs)\b", re.IGNORECASE)


def _utf8_byte_length(text: str) -> int | None:
    try:
        return len(text.encode("utf-8"))
    except UnicodeEncodeError:
        return None


def extract_pelican_html(text: str, *, truncated: bool = False) -> tuple[str | None, str | None]:
    """Extract and validate standalone HTML/SVG output without executing it."""
    raw = (text or "").strip()
    if not raw:
        return None, "empty_output"
    if truncated:
        return None, "max_tokens"
    raw_bytes = _utf8_byte_length(raw)
    if raw_bytes is None:
        return None, "invalid_encoding"
    if raw_bytes > PELICAN_MAX_HTML_BYTES:
        return None, "too_large"

    fenced = _PELICAN_FENCE_RE.search(raw)
    html = fenced.group(1).strip() if fenced and fenced.group(1).strip() else raw

    # Slice directly using regex positions on the original string (never `.lower()` indexes).
    start_match = _PELICAN_START_RE.search(html)
    if start_match is None:
        return None, "no_html"
    html = html[start_match.start():].strip()

    if _PELICAN_BARE_SVG_RE.match(html):
        end_matches = list(_PELICAN_SVG_END_RE.finditer(html))
        if not end_matches:
            return None, "no_html"
        html = html[:end_matches[-1].end()]
        if not _PELICAN_SVG_INNER_RE.search(html):
            return None, "no_html"
    else:
        html_ends = list(_PELICAN_HTML_END_RE.finditer(html))
        if html_ends:
            html = html[:html_ends[-1].end()]
        else:
            # Allow doctype/html fragments without explicit </html> only if they close </body> or </svg>.
            closing = list(re.finditer(r"</(?:body|svg|script)>", html, re.IGNORECASE))
            if not closing:
                return None, "no_html"
            html = html[:closing[-1].end()]
        if not _PELICAN_DRAWABLE_RE.search(html):
            return None, "no_html"

    final_bytes = _utf8_byte_length(html)
    if final_bytes is None:
        return None, "invalid_encoding"
    if final_bytes > PELICAN_MAX_HTML_BYTES:
        return None, "too_large"
    return html, None
