"""Plain-text offer description extraction and search snippet helpers.

Intentionally has zero database or application settings dependencies so it can
be imported safely by API services, pipeline importers, and standalone database
migrations.
"""
from __future__ import annotations

from html.parser import HTMLParser
import re
from typing import Any, Iterable
import unicodedata

DEFAULT_DESCRIPTION_LIMIT = 4000
_WHITESPACE_RE = re.compile(r"\s+")


class _DescriptionParser(HTMLParser):
    block_tags = {"br", "div", "li", "p", "section", "table", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}
    ignored_tags = {"script", "style"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.ignored_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.ignored_tags:
            self.ignored_depth += 1
        elif self.ignored_depth == 0 and tag in self.block_tags:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.ignored_tags:
            self.ignored_depth = max(0, self.ignored_depth - 1)
        elif self.ignored_depth == 0 and tag in self.block_tags:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.ignored_depth == 0:
            self.parts.append(data)


def plain_text(value: Any, limit: int = DEFAULT_DESCRIPTION_LIMIT) -> str:
    if not isinstance(value, str) or not value.strip():
        return ""
    parser = _DescriptionParser()
    parser.feed(value)
    parser.close()
    lines = [" ".join(line.split()) for line in "".join(parser.parts).splitlines()]
    return "\n".join(line for line in lines if line)[:limit]


def extract_raw_description(raw_json: Any, limit: int = DEFAULT_DESCRIPTION_LIMIT) -> str:
    """Extract clean plain-text description from raw merchant JSON."""
    if not isinstance(raw_json, dict):
        return ""
    primary = plain_text(raw_json.get("description"), limit)
    secondary = plain_text(raw_json.get("content"), limit)
    if primary and secondary:
        primary_norm = _WHITESPACE_RE.sub("", primary).casefold()
        secondary_norm = _WHITESPACE_RE.sub("", secondary).casefold()
        if secondary_norm and secondary_norm not in primary_norm:
            if primary_norm in secondary_norm:
                return secondary[:limit]
            return f"{primary}\n{secondary}"[:limit]
        return primary
    return primary or secondary


def _nfkc_casefold(value: str) -> str:
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", value).casefold())


def _is_hangul_jamo_or_syllable(ch: str) -> bool:
    code = ord(ch)
    return (0x1100 <= code <= 0x11FF) or (0xAC00 <= code <= 0xD7A3)


def _merges_in_nfc(cluster_text: str, next_ch: str) -> bool:
    if unicodedata.combining(next_ch) > 0:
        return True
    code = ord(next_ch)
    if 0x1160 <= code <= 0x11FF and _is_hangul_jamo_or_syllable(cluster_text[-1]):
        return True
    # Catch rare ccc=0 canonical composition pairs (e.g. Indic two-part vowels).
    prev_nfc = unicodedata.normalize("NFC", cluster_text)
    merged_nfc = unicodedata.normalize("NFC", cluster_text + next_ch)
    return len(merged_nfc) <= len(prev_nfc)


def _fold_with_source_map(source: str) -> tuple[str, list[int], list[int]]:
    """NFKC_Casefold ``source`` while preserving exact [start, end) source spans.

    Decomposes each character via NFKD first (so compatibility characters like
    Hangul compatibility Jamo U+3131/U+314F become standard Jamo U+1100/U+1161),
    re-groups every pair that NFC composes across cluster boundaries, then
    applies NFKC_Casefold per composed cluster.
    """
    decomposed: list[tuple[str, int, int]] = []
    for idx, ch in enumerate(source):
        for piece in unicodedata.normalize("NFKD", ch):
            decomposed.append((piece, idx, idx + 1))

    folded_parts: list[str] = []
    orig_starts: list[int] = []
    orig_ends: list[int] = []

    i = 0
    total = len(decomposed)
    while i < total:
        cluster_chars = [decomposed[i][0]]
        span_start = decomposed[i][1]
        span_end = decomposed[i][2]
        j = i + 1
        while j < total and _merges_in_nfc("".join(cluster_chars), decomposed[j][0]):
            cluster_chars.append(decomposed[j][0])
            if decomposed[j][1] < span_start:
                span_start = decomposed[j][1]
            if decomposed[j][2] > span_end:
                span_end = decomposed[j][2]
            j += 1
        folded = _nfkc_casefold("".join(cluster_chars))
        folded_parts.append(folded)
        for _ in folded:
            orig_starts.append(span_start)
            orig_ends.append(span_end)
        i = j

    return "".join(folded_parts), orig_starts, orig_ends


def extract_match_snippet(
    description_text: str,
    term_groups: Iterable[tuple[str, ...]],
    *,
    title: str = "",
    max_length: int = 130,
) -> tuple[str, list[str]]:
    """Return a concise plain-text snippet around description-only query matches.

    Only returns a snippet when at least one search term group matches inside
    ``description_text`` and is NOT already present in ``title``. This avoids
    adding noise to rows whose title already explains why they matched.
    """
    if not description_text:
        return "", []
    title_folded = _nfkc_casefold(title or "")
    matches = []
    for variants in term_groups:
        clean = tuple(_nfkc_casefold(v) for v in variants if v and v.strip())
        if clean:
            matches.append((clean, any(v in title_folded for v in clean)))
    # A title hit for every group rules out a description-only snippet.
    # Avoid building per-character Unicode offsets for long merchant copy.
    if all(in_title for _, in_title in matches):
        return "", []
    compact_desc = _WHITESPACE_RE.sub(" ", description_text).strip()
    if not compact_desc:
        return "", []

    desc_folded, orig_starts, orig_ends = _fold_with_source_map(compact_desc)

    has_desc_only_match = False
    best_span: tuple[int, int] | None = None
    matched_variants: list[str] = []

    for clean_variants, in_title in matches:
        hit_pos: int | None = None
        hit_variant = ""
        for variant in clean_variants:
            pos = desc_folded.find(variant)
            if pos != -1 and (hit_pos is None or pos < hit_pos):
                hit_pos = pos
                hit_variant = variant
        if hit_pos is not None:
            src_start = orig_starts[hit_pos]
            src_end = orig_ends[hit_pos + len(hit_variant) - 1]
            if not in_title:
                has_desc_only_match = True
                if best_span is None or src_start < best_span[0]:
                    best_span = (src_start, src_end)
            if hit_variant not in matched_variants:
                matched_variants.append(hit_variant)

    if not has_desc_only_match or best_span is None:
        return "", []

    src_len = len(compact_desc)
    anchor_start, anchor_end = best_span
    window_len = max(max_length, anchor_end - anchor_start)
    lead = max(24, window_len // 3)
    start = max(0, anchor_start - lead)
    end = min(src_len, max(anchor_end, start + window_len))
    if end - start < window_len and start > 0:
        start = max(0, end - window_len)

    snippet = compact_desc[start:end].strip()
    if start > 0:
        snippet = "…" + snippet
    if end < src_len:
        snippet = snippet + "…"

    snippet_folded = _nfkc_casefold(snippet)
    active_terms = [v for v in matched_variants if v in snippet_folded]
    return snippet, active_terms
