// Scripts may animate inside the sandboxed iframe; subresource network requests are blocked by CSP.
export const PELICAN_CSP = `<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data: blob:; media-src data: blob:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; font-src data:; connect-src 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'">`;

const FENCE_RE = /```(?:html|xml|svg)?([\s\S]*?)```/i;
const START_RE = /<(?:!doctype\s+html|html|svg)(?=[\s>])/i;
const BARE_SVG_RE = /^<svg(?=[\s>])/i;

export function extractPelicanHtml(raw: string): string {
  let html = (raw || "").trim();
  const fenced = html.match(FENCE_RE);
  if (fenced?.[1]?.trim()) html = fenced[1].trim();
  const startMatch = html.match(START_RE);
  if (!startMatch || startMatch.index === undefined) return "";
  html = html.slice(startMatch.index).trim();

  if (BARE_SVG_RE.test(html)) {
    const svgEnds = Array.from(html.matchAll(/<\/svg>/gi));
    if (svgEnds.length > 0) {
      const last = svgEnds[svgEnds.length - 1];
      html = html.slice(0, (last.index ?? 0) + last[0].length);
    }
    // Bare SVG: centre it and scale it down to the frame instead of the default 8px page margin.
    html = `<html><head><meta charset="utf-8"><title>Pelican test</title><style>html,body{margin:0;height:100%}body{display:flex;align-items:center;justify-content:center;background:#fff}svg{max-width:100%;max-height:100%}</style></head><body>${html}</body></html>`;
  } else {
    const htmlEnds = Array.from(html.matchAll(/<\/html>/gi));
    if (htmlEnds.length > 0) {
      const last = htmlEnds[htmlEnds.length - 1];
      html = html.slice(0, (last.index ?? 0) + last[0].length);
    }
  }
  // A CSP <meta> only covers markup parsed after it, so it leads the document rather than
  // following the model's <head>, which a comment or an earlier script could precede.
  return `<!doctype html>${PELICAN_CSP}${html.replace(/^<!doctype[^>]*>/i, "")}`;
}
