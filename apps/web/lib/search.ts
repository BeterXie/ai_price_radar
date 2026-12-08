export const SORT_OPTIONS = [
  { value: "", label: "默认低价", searchLabel: "相关优先" },
  { value: "price_asc", label: "价格从低到高" },
  { value: "price_desc", label: "价格从高到低" },
  { value: "updated", label: "最新更新" },
  { value: "heat", label: "近期热度" },
] as const;

export function normalizeSearchQuery(value: string): string {
  return value.normalize("NFKC").replace(/[\u200b-\u200d\ufeff]/g, "").replace(/\s+/g, " ").trim();
}

export function buildSearchHref(action: string, value: string, filters: Record<string, string> = {}): string {
  const params = new URLSearchParams(Object.entries(filters).filter(([, value]) => Boolean(value)));
  // A new search starts at the beginning of the current offer scope.
  for (const key of ["q", "page", "offset", "snapshot"]) params.delete(key);
  const query = normalizeSearchQuery(value);
  if (query) params.set("q", query);
  return `${action}${params.size ? `?${params}` : ""}`;
}

export function buildFilterHref(
  action: string,
  current: Record<string, string>,
  updates: Record<string, string | null | undefined>,
): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(current)) {
    if (!value || ["page", "offset", "snapshot"].includes(key)) continue;
    params.set(key, value);
  }
  for (const [key, value] of Object.entries(updates)) {
    if (value === null || value === undefined || value === "") {
      params.delete(key);
    } else {
      params.set(key, value);
    }
  }
  return `${action}${params.size ? `?${params}` : ""}`;
}

export type HighlightSegment = { text: string; matched: boolean };

// Complete Unicode NFKD -> casefold delta beyond String.prototype.toLowerCase(),
// verified across all 1,114,112 code points to match Python's NFKC(NFKC(s).casefold()).
// Polytonic Greek iota subscripts (e.g. ᾳ -> αι) decompose via NFKD to base + U+0345
// and fold through "\u0345": "\u03b9".
const NFKD_CASEFOLD_MAP: Record<string, string> = {
  "\u00df": "ss",
  "\u0130": "i\u0307",
  "\u017f": "s",
  "\u0345": "\u03b9",
  "\u03c2": "\u03c3",
  "\u00b5": "\u03bc",
  "\u03d0": "\u03b2",
  "\u03d1": "\u03b8",
  "\u03d5": "\u03c6",
  "\u03d6": "\u03c0",
  "\u03f0": "\u03ba",
  "\u03f1": "\u03c1",
  "\u03f5": "\u03b5",
  "\u1c80": "\u0432",
  "\u1c81": "\u0434",
  "\u1c82": "\u043e",
  "\u1c83": "\u0441",
  "\u1c84": "\u0442",
  "\u1c85": "\u0442",
  "\u1c86": "\u044a",
  "\u1c87": "\u0463",
  "\u1c88": "\ua64b",
  "\u1e9e": "ss",
  "\u1fbe": "\u03b9",
};

const COMBINING_MARK_RE = /^\p{M}$/u;

function isHangulJamoOrSyllable(cp: number): boolean {
  return (cp >= 0x1100 && cp <= 0x11ff) || (cp >= 0xac00 && cp <= 0xd7a3);
}

function foldNfkdUnit(ch: string): string {
  const cp = ch.codePointAt(0)!;
  // Cherokee casefolds to its uppercase block U+13A0..U+13F5.
  if (cp >= 0x13a0 && cp <= 0x13f5) return ch;
  if (cp >= 0x13f8 && cp <= 0x13fd) return String.fromCodePoint(cp - 8);
  if (cp >= 0xab70 && cp <= 0xabbf) return String.fromCodePoint(cp - 0xab70 + 0x13a0);
  const lower = ch.toLowerCase();
  return NFKD_CASEFOLD_MAP[lower] || lower;
}

function nfkcCasefold(value: string): string {
  let out = "";
  for (const ch of value.normalize("NFKD")) {
    out += foldNfkdUnit(ch);
  }
  return out.normalize("NFKC");
}

function mergesInNfc(clusterText: string, nextChar: string): boolean {
  if (COMBINING_MARK_RE.test(nextChar)) return true;
  const nextCp = nextChar.codePointAt(0)!;
  const lastCp = [...clusterText].pop()!.codePointAt(0)!;
  if (nextCp >= 0x1160 && nextCp <= 0x11ff && isHangulJamoOrSyllable(lastCp)) return true;
  return (clusterText + nextChar).normalize("NFC").length <= clusterText.normalize("NFC").length;
}

/**
 * Split plain text into matched / unmatched segments for safe React <mark>
 * rendering (no HTML parsing or dangerouslySetInnerHTML).
 *
 * Uses the exact same NFKD -> NFC cluster grouping -> NFKC_Casefold pipeline
 * as the backend snippet extractor so compatibility Jamo (ㄱㅏ <-> 가),
 * combining marks, polytonic Greek (ᾳ <-> αι), eszett, and emoji surrogate
 * pairs highlight with exact UTF-16 slices.
 */
export function highlightMatchSegments(text: string, terms: readonly string[]): HighlightSegment[] {
  if (!text) return [];
  const needles = [...new Set(
    terms
      .map((term) => nfkcCasefold(term).trim())
      .filter((term) => term.length > 0),
  )].sort((a, b) => b.length - a.length);
  if (!needles.length) return [{ text, matched: false }];

  const decomposed: { ch: string; start: number; end: number }[] = [];
  for (let i = 0; i < text.length; ) {
    const cp = text.codePointAt(i)!;
    const raw = String.fromCodePoint(cp);
    const nextIdx = i + raw.length;
    for (const piece of raw.normalize("NFKD")) {
      decomposed.push({ ch: piece, start: i, end: nextIdx });
    }
    i = nextIdx;
  }

  let haystack = "";
  const origStarts: number[] = [];
  const origEnds: number[] = [];
  for (let i = 0; i < decomposed.length; ) {
    let cluster = decomposed[i].ch;
    let spanStart = decomposed[i].start;
    let spanEnd = decomposed[i].end;
    let j = i + 1;
    while (j < decomposed.length && mergesInNfc(cluster, decomposed[j].ch)) {
      cluster += decomposed[j].ch;
      if (decomposed[j].start < spanStart) spanStart = decomposed[j].start;
      if (decomposed[j].end > spanEnd) spanEnd = decomposed[j].end;
      j += 1;
    }
    const folded = nfkcCasefold(cluster);
    haystack += folded;
    for (let u = 0; u < folded.length; u += 1) {
      origStarts.push(spanStart);
      origEnds.push(spanEnd);
    }
    i = j;
  }

  const ranges: [number, number][] = [];
  for (const needle of needles) {
    let from = 0;
    while (from < haystack.length) {
      const idx = haystack.indexOf(needle, from);
      if (idx === -1) break;
      const start = origStarts[idx];
      const end = origEnds[idx + needle.length - 1];
      if (start !== undefined && end !== undefined && end > start) {
        ranges.push([start, end]);
      }
      from = idx + Math.max(1, needle.length);
    }
  }
  if (!ranges.length) return [{ text, matched: false }];

  ranges.sort((a, b) => a[0] - b[0] || b[1] - a[1]);
  const merged: [number, number][] = [];
  for (const [start, end] of ranges) {
    const prev = merged[merged.length - 1];
    if (prev && start <= prev[1]) {
      prev[1] = Math.max(prev[1], end);
    } else {
      merged.push([start, end]);
    }
  }

  const segments: HighlightSegment[] = [];
  let cursor = 0;
  for (const [start, end] of merged) {
    if (start > cursor) segments.push({ text: text.slice(cursor, start), matched: false });
    segments.push({ text: text.slice(start, end), matched: true });
    cursor = end;
  }
  if (cursor < text.length) segments.push({ text: text.slice(cursor), matched: false });
  return segments;
}
