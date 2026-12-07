const BASE32_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
const BASE32_LOOKUP = new Map<string, number>(
  BASE32_ALPHABET.split("").map((char, index) => [char, index]),
);

export type ParsedTotpInput = {
  name: string;
  issuer: string;
  secret: string;
  digits: 6 | 8;
  period: number;
  note: string;
};

export function encodeBase32(bytes: Uint8Array): string {
  let output = "";
  let buffer = 0;
  let bitsLeft = 0;
  for (let i = 0; i < bytes.length; i += 1) {
    buffer = (buffer << 8) | bytes[i];
    bitsLeft += 8;
    while (bitsLeft >= 5) {
      bitsLeft -= 5;
      output += BASE32_ALPHABET[(buffer >>> bitsLeft) & 0x1f];
    }
  }
  if (bitsLeft > 0) {
    output += BASE32_ALPHABET[(buffer << (5 - bitsLeft)) & 0x1f];
  }
  return output;
}

/**
 * Normalize and validate a Base32 TOTP secret (RFC 4648).
 * Re-encodes decoded bytes so unused trailing Base32 padding bits produce one
 * canonical secret string (matching backend deduplication).
 */
export function normalizeTotpSecret(raw: string): string | null {
  const cleaned = String(raw || "")
    .replace(/[\s\-]+/g, "")
    .toUpperCase();
  if (!cleaned || !/^[A-Z2-7]+=*$/.test(cleaned)) return null;
  const stripped = cleaned.replace(/=+$/, "");
  if (stripped.length < 8 || stripped.length > 256) return null;
  // Valid Base32 unpadded lengths modulo 8 cannot be 1, 3, or 6.
  const mod = stripped.length % 8;
  if (mod === 1 || mod === 3 || mod === 6) return null;
  const decoded = decodeBase32(stripped);
  if (!decoded || decoded.length < 5) return null;
  return encodeBase32(decoded);
}

export function decodeBase32(secret: string): Uint8Array | null {
  const cleaned = secret.replace(/[\s\-=]+/g, "").toUpperCase();
  if (!cleaned) return null;
  const bytes: number[] = [];
  let buffer = 0;
  let bitsLeft = 0;

  for (let i = 0; i < cleaned.length; i += 1) {
    const value = BASE32_LOOKUP.get(cleaned[i]);
    if (value === undefined) return null;
    buffer = (buffer << 5) | value;
    bitsLeft += 5;
    if (bitsLeft >= 8) {
      bitsLeft -= 8;
      bytes.push((buffer >>> bitsLeft) & 0xff);
    }
  }
  return new Uint8Array(bytes);
}

/**
 * Compute RFC 6238 TOTP (HMAC-SHA1) using standard Web Crypto API.
 */
export async function generateTotpCode(
  secret: string,
  options?: { digits?: number; period?: number; timestampMs?: number },
): Promise<string> {
  const normalized = normalizeTotpSecret(secret);
  if (!normalized) throw new Error("无效的 Base32 2FA 密钥");
  const keyBytes = decodeBase32(normalized);
  if (!keyBytes) throw new Error("无法解码 2FA 密钥");

  const digits = options?.digits === 8 ? 8 : 6;
  const period = options?.period && options.period >= 15 && options.period <= 120 ? Math.floor(options.period) : 30;
  const timestampMs = options?.timestampMs ?? Date.now();
  const counter = Math.floor(timestampMs / 1000 / period);

  const counterBuffer = new ArrayBuffer(8);
  const view = new DataView(counterBuffer);
  const high = Math.floor(counter / 0x100000000);
  const low = counter >>> 0;
  view.setUint32(0, high, false);
  view.setUint32(4, low, false);

  const subtle = globalThis.crypto?.subtle;
  if (!subtle) {
    throw new Error("当前浏览器环境不支持 Web Crypto API");
  }

  const keyCopy = new Uint8Array(keyBytes.byteLength);
  keyCopy.set(keyBytes);

  const cryptoKey = await subtle.importKey(
    "raw",
    keyCopy,
    { name: "HMAC", hash: "SHA-1" },
    false,
    ["sign"],
  );
  const signature = await subtle.sign("HMAC", cryptoKey, counterBuffer);
  const hmac = new Uint8Array(signature);

  const offset = hmac[hmac.length - 1] & 0x0f;
  const binary =
    ((hmac[offset] & 0x7f) << 24) |
    ((hmac[offset + 1] & 0xff) << 16) |
    ((hmac[offset + 2] & 0xff) << 8) |
    (hmac[offset + 3] & 0xff);

  const modulo = digits === 8 ? 100_000_000 : 1_000_000;
  return String(binary % modulo).padStart(digits, "0");
}

export function totpRemainingSeconds(period = 30, timestampMs: number = Date.now()): number {
  const safePeriod = period >= 15 && period <= 120 ? Math.floor(period) : 30;
  const elapsed = Math.floor(timestampMs / 1000) % safePeriod;
  return safePeriod - elapsed;
}

export function formatTotpCode(code: string): string {
  if (code.length === 6) return `${code.slice(0, 3)} ${code.slice(3)}`;
  if (code.length === 8) return `${code.slice(0, 4)} ${code.slice(4)}`;
  return code;
}

export function maskTotpSecret(secret: string): string {
  const clean = secret.trim();
  if (!clean) return "";
  // Never expose Base32 characters by default (short 10-char secrets would otherwise
  // be trivially brute-forceable using the live TOTP code displayed alongside).
  return "•••• •••• ••••";
}

function parseOtpAuthUri(line: string): ParsedTotpInput | null {
  if (!line.toLowerCase().startsWith("otpauth://totp/")) return null;
  try {
    const parsed = new URL(line);
    const secret = normalizeTotpSecret(parsed.searchParams.get("secret") || "");
    if (!secret) return null;

    // Reject unsupported TOTP parameters instead of silently producing wrong codes.
    const rawAlg = (parsed.searchParams.get("algorithm") || "").trim().toUpperCase();
    if (rawAlg && rawAlg !== "SHA1" && rawAlg !== "SHA-1") {
      return null;
    }

    const rawDigitsParam = (parsed.searchParams.get("digits") || "").trim();
    let digits: 6 | 8 = 6;
    if (rawDigitsParam) {
      if (rawDigitsParam === "6") digits = 6;
      else if (rawDigitsParam === "8") digits = 8;
      else return null;
    }

    const rawPeriodParam = (parsed.searchParams.get("period") || "").trim();
    let period = 30;
    if (rawPeriodParam) {
      if (!/^\d+$/.test(rawPeriodParam)) return null;
      const parsedPeriod = Number(rawPeriodParam);
      if (!Number.isInteger(parsedPeriod) || parsedPeriod < 15 || parsedPeriod > 120) {
        return null;
      }
      period = parsedPeriod;
    }

    const rawLabel = decodeURIComponent(parsed.pathname.replace(/^\/+/, "")).trim();
    const paramIssuer = (parsed.searchParams.get("issuer") || "").trim();
    let issuer = paramIssuer;
    let name = rawLabel;
    if (rawLabel.includes(":")) {
      const [labelIssuer, ...rest] = rawLabel.split(":");
      if (!issuer) issuer = labelIssuer.trim();
      name = rest.join(":").trim() || rawLabel;
    }

    return {
      name: (name || issuer || "").slice(0, 120),
      issuer: issuer.slice(0, 120),
      secret,
      digits,
      period,
      note: "",
    };
  } catch {
    return null;
  }
}

function detectDelimiter(line: string): string | RegExp | null {
  if (line.includes("|")) return "|";
  if (line.includes("----")) return "----";
  if (line.includes("\t")) return "\t";
  if (line.includes(",")) return ",";
  if (/[:：]/.test(line)) return /[:：]/;
  return null;
}

function secretCandidateFromToken(token: string, minLen: number): string | null {
  if (token.includes("@") || token.includes("://")) return null;
  const normalized = normalizeTotpSecret(token);
  if (!normalized || normalized.length < minLen) return null;
  return normalized;
}

/**
 * Parse a single line of user input. Supports:
 * - `otpauth://totp/...` URI (SHA-1, 6 or 8 digits, 15..120s period)
 * - Explicit delimited lines: `名称|密钥`, `名称----密钥`, `名称\t密钥`, `名称,密钥`, `名称:密钥`
 * - `UID|密码|2FA密钥|邮箱|...` (2fa.fun batch format — prefers fixed slot index 2 and rejects ambiguous lines)
 * - Bare Base32 secret (with optional spaces or single hyphens)
 */
export function parseTotpLine(rawLine: string, fallbackName = ""): ParsedTotpInput | null {
  const line = String(rawLine || "").trim();
  if (!line) return null;

  const fromUri = parseOtpAuthUri(line);
  if (fromUri) {
    return {
      ...fromUri,
      name: fromUri.name || fallbackName.trim().slice(0, 120),
    };
  }
  // If input looks like an otpauth URI that failed validation (e.g. SHA-256 or hotp), reject immediately.
  if (line.toLowerCase().startsWith("otpauth://")) {
    return null;
  }

  // Check explicit delimiters BEFORE bare-secret normalization so `NAME----SECRET`
  // or `NAME\tSECRET` is split instead of having delimiters stripped and concatenated.
  const delimiter = detectDelimiter(line);
  if (delimiter) {
    // Preserve empty columns so fixed column indices (e.g. `UID||2FA|email`) do not shift.
    const parts = line.split(delimiter).map((part) => part.trim());
    if (parts.length >= 2) {
      let secretIdx = -1;
      let secretValue: string | null = null;

      if (parts.length === 2) {
        if (!parts[0] || !parts[1]) return null;
        // Strict `name|secret` pair: the right-hand column must be a valid Base32 secret.
        const right = secretCandidateFromToken(parts[1], 8);
        if (!right) return null;
        secretIdx = 1;
        secretValue = right;
      } else {
        // Multi-column batch format (e.g. `UID|password|2FA|email|...`):
        // Prefer canonical column index 2 first to avoid misclassifying passwords/tokens.
        const canonicalSlot = parts[2] ? secretCandidateFromToken(parts[2], 16) : null;
        if (canonicalSlot) {
          secretIdx = 2;
          secretValue = canonicalSlot;
        } else {
          // Otherwise require an unambiguous single >=16-char Base32 candidate
          // (skipping column 1 which typically carries the account password).
          const matches: { idx: number; value: string }[] = [];
          for (let i = 0; i < parts.length; i += 1) {
            if (i === 1 || !parts[i]) continue;
            const candidate = secretCandidateFromToken(parts[i], 16);
            if (candidate) matches.push({ idx: i, value: candidate });
          }
          if (matches.length === 1) {
            secretIdx = matches[0].idx;
            secretValue = matches[0].value;
          } else {
            return null;
          }
        }
      }

      if (!secretValue) return null;
      const firstNonEmptyOther = parts.find((part, idx) => idx !== secretIdx && part.length > 0) || "";
      const labelCandidate = secretIdx === 0 ? firstNonEmptyOther : (parts[0] || firstNonEmptyOther);
      const resolvedName = (fallbackName.trim() || labelCandidate).slice(0, 120);
      return {
        name: resolvedName,
        issuer: "",
        secret: secretValue,
        digits: 6,
        period: 30,
        note: "",
      };
    }
    return null;
  }

  // Bare Base32 secret (allows single spaces or single hyphens for grouped readability).
  const direct = normalizeTotpSecret(line);
  if (direct) {
    return {
      name: fallbackName.trim().slice(0, 120),
      issuer: "",
      secret: direct,
      digits: 6,
      period: 30,
      note: "",
    };
  }

  return null;
}

export function parseTotpBatch(
  rawText: string,
  fallbackName = "",
): { entries: ParsedTotpInput[]; invalidLines: string[] } {
  const nonEmptyLines = String(rawText || "")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);

  const entries: ParsedTotpInput[] = [];
  const invalidLines: string[] = [];
  const seen = new Set<string>();

  for (const line of nonEmptyLines) {
    const parsed = parseTotpLine(line, nonEmptyLines.length === 1 ? fallbackName : "");
    if (!parsed) {
      invalidLines.push(line);
      continue;
    }
    if (seen.has(parsed.secret)) continue;
    seen.add(parsed.secret);
    entries.push(parsed);
  }

  return { entries, invalidLines };
}
