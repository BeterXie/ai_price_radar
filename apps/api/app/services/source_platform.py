from __future__ import annotations

import hashlib
import ipaddress
import re
import urllib.parse
from dataclasses import dataclass
from price_radar_http.platform_16688 import HOSTS as PLATFORM_16688_HOSTS, canonical_url as canonical_16688_url


SOURCE_PLATFORM_LABELS = {
    "ldxp": "链动小铺",
    "yunmao": "云猫寄售",
    "dujiao_next": "Dujiao-Next",
    "merchant_json": "商家 Feed",
    "woocommerce": "WooCommerce",
    "16688": "16688",
    "kmdian": "卡密小店",
    "schema_org": "Schema.org",
    "acg_faka": "异次元/ACG-Faka",
    "other": "其他独立站",
}

SOURCE_PLATFORM_GROUP_LABELS = {
    "ldxp": "链动小铺",
    "yunmao": "云猫寄售",
    "16688": "16688",
    "kmdian": "卡密小店",
    "independent": "独立站点",
}
INDEPENDENT_SOURCE_PLATFORMS = frozenset(SOURCE_PLATFORM_LABELS) - {"ldxp", "yunmao", "16688", "kmdian"}

SOURCE_KIND_BY_PLATFORM = {
    "ldxp": "public_page",
    "yunmao": "public_page",
    "dujiao_next": "public_api",
    "merchant_json": "public_feed",
    "woocommerce": "public_api",
    "16688": "public_api",
    "kmdian": "platform_api",
    "schema_org": "structured_data",
    "acg_faka": "public_api",
    "other": "public_page",
}

SOURCE_KIND_LABELS = {
    "public_page": "公开页面",
    "public_api": "公开 API",
    "platform_api": "平台 API",
    "public_feed": "公开 Feed",
    "structured_data": "结构化数据",
}

PLATFORM_ALIASES = {
    "merchant_feed": "merchant_json",
}

DISABLED_SOURCE_PLATFORMS: set[str] = set()


def get_disabled_source_platforms() -> set[str]:
    return set(DISABLED_SOURCE_PLATFORMS)


def is_source_platform_disabled(value: str) -> bool:
    return canonical_source_platform(value) in DISABLED_SOURCE_PLATFORMS

LDXP_HOSTS = {"pay.ldxp.cn", "www.ldxp.cn", "ldxp.cn", "wzyp.cn", "www.wzyp.cn"}
LDXP_INDEPENDENT_HOSTS = {"catfk.com"}
PLATFORM_16688_PATH = re.compile(r"^/shop/([A-Za-z0-9._~-]+)$", re.IGNORECASE)
PLATFORM_16688_GOODS_PATH = re.compile(r"^/goods/([A-Za-z0-9._~-]+)$", re.IGNORECASE)


def canonical_source_platform(value: str) -> str:
    normalized = str(value or "").strip().casefold().replace("-", "_")
    return PLATFORM_ALIASES.get(normalized, normalized)


def public_source_platform(value: str, source_url: str = "") -> str:
    """Resolve marketplace identity separately from its shared intake connector."""
    platform = canonical_source_platform(value)
    normalized_url = str(source_url or "").strip().casefold()
    if platform == "ldxp" and any(
        normalized_url.startswith(f"https://{host}/") for host in LDXP_INDEPENDENT_HOSTS
    ):
        return "yunmao"
    return platform


def _yunmao_url(source_url_column):
    from sqlalchemy import func, or_

    return or_(*(
        func.lower(func.trim(source_url_column)).like(f"https://{host}/%")
        for host in LDXP_INDEPENDENT_HOSTS
    ))


def public_source_platform_column(platform_column, source_url_column):
    from sqlalchemy import and_, case

    return case(
        (and_(platform_column == "ldxp", _yunmao_url(source_url_column)), "yunmao"),
        else_=platform_column,
    )


def source_platform_condition(platform_column, source_url_column, value: str):
    """Keep the indexed connector visible to PostgreSQL when filtering public shops."""
    from sqlalchemy import and_, or_

    platform = canonical_source_platform(value)
    if platform == "yunmao":
        return or_(platform_column == "yunmao", and_(platform_column == "ldxp", _yunmao_url(source_url_column)))
    if platform == "ldxp":
        return and_(platform_column == "ldxp", _yunmao_url(source_url_column).is_not(True))
    return platform_column.in_(source_platform_filter_values(platform))


def source_platform_label(value: str, source_url: str = "") -> str:
    platform = public_source_platform(value, source_url)
    if platform == "independent":
        return SOURCE_PLATFORM_GROUP_LABELS[platform]
    return SOURCE_PLATFORM_LABELS.get(platform, SOURCE_PLATFORM_LABELS["other"])


def source_platform_group(value: str) -> str:
    platform = canonical_source_platform(value)
    return "independent" if platform in INDEPENDENT_SOURCE_PLATFORMS else platform


def source_platform_filter_values(value: str) -> tuple[str, ...]:
    platform = canonical_source_platform(value)
    if platform == "independent":
        return tuple(sorted(INDEPENDENT_SOURCE_PLATFORMS))
    return (platform,)


def source_kind(value: str) -> str:
    return SOURCE_KIND_BY_PLATFORM.get(canonical_source_platform(value), "public_page")


def source_kind_label(value: str) -> str:
    return SOURCE_KIND_LABELS.get(value, value)


def workflow_status(value: str) -> str:
    return {
        "queued": "approved",
        "validating": "detecting",
        "validated": "approved",
        "onboarded": "published",
        "no_products": "validation_failed",
    }.get(value, value)


@dataclass(frozen=True, slots=True)
class SourceDetection:
    platform: str
    source_url: str
    source_key: str
    shop_token: str


FORBIDDEN_HOSTS = {"localhost", "0.0.0.0", "127.0.0.1", "::1"}
FORBIDDEN_HOST_SUFFIXES = (
    ".local",
    ".internal",
    ".lan",
    ".home",
    ".corp",
    ".intranet",
    ".priv",
    ".arpa",
)


def normalize_public_https_url(value: object) -> str:
    """Normalize a URL without DNS resolution or outbound network access."""
    url_str = str(value or "").strip()
    if any(ch in url_str for ch in ("\r", "\n", "\t", "\0", " ")):
        raise ValueError("来源地址包含非法控制字符或空格")
    parsed = urllib.parse.urlsplit(url_str)
    host = (parsed.hostname or "").casefold().rstrip(".")
    try:
        host = host.encode('idna').decode('ascii').casefold().rstrip('.')
    except UnicodeError as exc:
        raise ValueError("来源地址域名无效") from exc
    if parsed.scheme.casefold() != "https" or not host or parsed.username or parsed.password:
        raise ValueError("来源地址必须是公开 HTTPS URL")
    if host in FORBIDDEN_HOSTS or host.endswith(FORBIDDEN_HOST_SUFFIXES):
        raise ValueError("来源地址不能指向本地或内部主机")
    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None
    if literal_ip is not None:
        if not literal_ip.is_global or literal_ip.is_loopback or literal_ip.is_private or literal_ip.is_link_local:
            raise ValueError("来源地址不能使用私有或保留 IP")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("来源地址端口无效") from exc
    if port == 0:
        raise ValueError("来源地址端口无效")
    rendered_host = f"[{host}]" if ":" in host else host
    netloc = f"{rendered_host}:{port}" if port and port != 443 else rendered_host
    return canonical_16688_url(urllib.parse.urlunsplit(("https", netloc, parsed.path or "/", parsed.query, "")))


def public_https_url_or_empty(value: object) -> str:
    """Return a normalized public HTTPS URL, or hide an unsafe legacy value."""
    try:
        normalized = normalize_public_https_url(value)
        original = urllib.parse.urlsplit(str(value or "").strip())
        parsed = urllib.parse.urlsplit(normalized)
        alias = re.fullmatch(r"/shop/([A-Za-z0-9._~-]{1,128})", parsed.path)
        if ((original.hostname or "").casefold() in {"16688.com.cn", "www.16688.com.cn"}
                and original.port in (None, 443) and not parsed.query and alias
                and re.fullmatch(r"S[0-9]+", alias[1]) is None):
            # Display the verified vanity URL verbatim at its official origin.
            # Intake and collector identity normalization remains unchanged.
            return parsed._replace(netloc="www.16688.com.cn").geturl()
        return normalized
    except ValueError:
        return ""

def _ldxp_detection(url: str) -> SourceDetection | None:
    parsed = urllib.parse.urlsplit(url)
    parts = [urllib.parse.unquote(part) for part in parsed.path.rstrip("/").split("/") if part]
    host = (parsed.hostname or "").casefold()
    if host not in LDXP_HOSTS | LDXP_INDEPENDENT_HOSTS or len(parts) != 2 or parts[0].casefold() != "shop":
        return None
    if host in LDXP_INDEPENDENT_HOSTS and parsed.port not in (None, 443):
        return None
    token = parts[1].strip()
    if not token or len(token) > 128 or any(character not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._~-" for character in token):
        return None
    if host in LDXP_INDEPENDENT_HOSTS:
        source_url = f"https://{host}/shop/{urllib.parse.quote(token, safe='._~-')}"
        # Compatible software does not imply a shared merchant namespace.
        identity = f"catfk:{token}"
        if len(identity) > 128:
            identity = "catfk:sha256:" + hashlib.sha256(token.casefold().encode()).hexdigest()
        return SourceDetection("ldxp", source_url, identity.casefold(), identity)
    canonical_host = "wzyp.cn" if host in {"wzyp.cn", "www.wzyp.cn"} else "pay.ldxp.cn"
    source_url = f"https://{canonical_host}/shop/{urllib.parse.quote(token, safe='._~-')}"
    return SourceDetection("ldxp", source_url, token.casefold(), token)


def _16688_detection(url: str) -> SourceDetection | None:
    parsed = urllib.parse.urlsplit(canonical_16688_url(url))
    host = (parsed.hostname or "").casefold()
    match_shop = PLATFORM_16688_PATH.fullmatch(parsed.path.rstrip("/"))
    match_goods = PLATFORM_16688_GOODS_PATH.fullmatch(parsed.path.rstrip("/"))
    if (
        host not in PLATFORM_16688_HOSTS
        or (match_shop is None and match_goods is None)
        or parsed.port not in (None, 443)
        or parsed.query
        or parsed.fragment
    ):
        return None
    if match_shop:
        shop_no = urllib.parse.unquote(match_shop.group(1)).strip()
        source_url = f"https://{host}/shop/{urllib.parse.quote(shop_no, safe='._~-')}"
        return SourceDetection("16688", source_url, source_url, f"16688-{shop_no}")
    goods_no = urllib.parse.unquote(match_goods.group(1)).strip()
    source_url = f"https://{host}/goods/{urllib.parse.quote(goods_no, safe='._~-')}"
    return SourceDetection("16688", source_url, source_url, f"16688-goods-{goods_no}")


def kmdian_identity(value: object) -> SourceDetection | None:
    """Recognize official public URLs; actual inventory is verified by the API importer."""
    try:
        parsed = urllib.parse.urlsplit(normalize_public_https_url(value))
    except ValueError:
        return None
    if parsed.hostname not in {"www.kmdian.com", "kmdian.com"} or parsed.port not in (None, 443):
        return None
    path = parsed.path.rstrip("/")
    code = r"([A-Za-z0-9_-]{1,100})"
    shop = re.fullmatch(r"/shop/" + code, path)
    goods = re.fullmatch(r"/(?:item|goods)/" + code, path)
    if not (shop or goods):
        return None
    identity = shop.group(1) if shop else goods.group(1)
    kind = "shop" if shop else "item"
    url = f"https://www.kmdian.com/{kind}/{identity}"
    return SourceDetection("kmdian", url, url, f"kmdian-{identity}" if shop else "")


def prepare_source_submission(value: object) -> SourceDetection:
    """Normalize a submission without DNS resolution or outbound network access."""
    normalized = normalize_public_https_url(value)
    if platform := kmdian_identity(normalized):
        return platform
    if ldxp := _ldxp_detection(normalized):
        return SourceDetection("unknown", ldxp.source_url, ldxp.source_key, ldxp.shop_token)
    if platform := _16688_detection(normalized):
        return SourceDetection("unknown", platform.source_url, platform.source_key, platform.shop_token)
    token = "source-" + hashlib.sha256(normalized.encode()).hexdigest()[:20]
    return SourceDetection("unknown", normalized, normalized, token)
