import io
import json
import socket

import pytest

from probe import PinnedHTTPSClient, ProbeResponse, probe_source


class StubClient:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.posts = []

    def normalize_url(self, value):
        return PinnedHTTPSClient.normalize_url(value)

    def get(self, value, *, accept):
        return next(self.responses)

    def post_json(self, value, payload, *, accept="application/json"):
        self.posts.append(value)
        return next(self.responses)


def response(document, *, status=200, content_type="application/json"):
    return ProbeResponse(status, {"content-type": content_type}, json.dumps(document).encode())


def test_detector_recognizes_dujiao_brand_overlay():
    client = StubClient([
        ProbeResponse(200, {"content-type": "text/html"}, b"<html></html>"),
        response({"status_code": 0, "data": {"brand": {"site_name": "Overlay Store"}}}),
        response({"status_code": 0, "data": [{}], "pagination": {"total": 7}}),
    ])
    result = probe_source("https://shop.example/products/item", client=client)
    assert result.detected_platform == "dujiao_next"
    assert result.source_url == "https://shop.example"
    assert result.shop_name == "Overlay Store"
    assert result.product_count == 7


def test_detector_recognizes_merchant_feed_from_entry_response():
    client = StubClient([
        response({"items": [{"name": "ChatGPT Plus"}], "shop": {"name": "Feed Store"}}),
    ])
    result = probe_source("https://feed.example/catalog.json", client=client)
    assert result.detected_platform == "merchant_json"
    assert result.shop_name == "Feed Store"


@pytest.mark.parametrize("host", ["www.16688.com.cn", "www.16688.store"])
def test_detector_recognizes_16688_alias_and_normalizes_shop_number(host):
    client = StubClient([
        response({"code": 1, "data": {"shop_no": "S343514", "name": "派大星（900多人群）"}}),
        response({"code": 1, "data": {"list": [{"goods_no": "G1"}, {"goods_no": "G2"}]}}),
    ])
    result = probe_source(f"https://{host}/shop/HARVEY", client=client)
    assert result.detected_platform == "16688"
    assert result.source_url == result.source_key == "https://www.16688.store/shop/S343514"
    assert result.shop_name == "派大星（900多人群）"
    assert result.product_count == 2
    assert client.posts == [
        "https://www.16688.com.cn/shopApi/shop/detail",
        "https://www.16688.com.cn/shopApi/goods/list",
    ]


def test_detector_recognizes_16688_goods_url_and_normalizes_to_shop_number():
    client = StubClient([
        response({"code": 1, "data": {"shop_no": "S358780", "goods_no": "G22076118"}}),
        response({"code": 1, "data": {"shop_no": "S358780", "name": "千羽ai批发"}}),
        response({"code": 1, "data": {"list": [{"goods_no": "G22076118"}, {"goods_no": "G2"}]}}),
    ])
    result = probe_source("https://www.16688.store/goods/G22076118", client=client)
    assert result.detected_platform == "16688"
    assert result.source_url == result.source_key == "https://www.16688.store/shop/S358780"
    assert result.shop_name == "千羽ai批发"
    assert result.product_count == 2
    assert client.posts == [
        "https://www.16688.com.cn/shopApi/goods/detail",
        "https://www.16688.com.cn/shopApi/shop/detail",
        "https://www.16688.com.cn/shopApi/goods/list",
    ]


def test_detector_recognizes_woocommerce_store_api_before_generic_json():
    client = StubClient([
        ProbeResponse(200, {"content-type": "text/html"}, b"<html></html>"),
        ProbeResponse(404, {}, b""),
        ProbeResponse(
            200,
            {"content-type": "application/json", "x-wp-total": "12"},
            json.dumps([{"id": 42, "name": "ChatGPT Plus", "prices": {"currency_code": "USD"}}]).encode(),
        ),
    ])
    result = probe_source("https://woo.example/products/chatgpt", client=client)
    assert result.detected_platform == "woocommerce"
    assert result.source_url == result.source_key == "https://woo.example"
    assert result.product_count == 12


def test_detector_recognizes_acg_faka_store():
    client = StubClient([
        ProbeResponse(200, {"content-type": "text/html"}, "<html><head><title>购物 - ACG Store</title></head></html>".encode()),
        ProbeResponse(404, {}, b""),  # dujiao
        ProbeResponse(404, {}, b""),  # woo
        response({
            "code": 200,
            "data": [
                {"id": 1, "name": "ChatGPT Plus", "price": "120.00"},
                {"id": 2, "name": "Claude Pro", "price": "130.00"},
            ],
        }),  # acg commodity
    ])
    result = probe_source("https://acg.example.com", client=client)
    assert result.detected_platform == "acg_faka"
    assert result.source_url == "https://acg.example.com"
    assert result.shop_name == "ACG Store"
    assert result.product_count == 2


def test_detector_recognizes_schema_org_product_page():
    document = b"""<html><script type="application/ld+json">
    {"@context":"https://schema.org","@type":"Product","name":"ChatGPT Plus"}
    </script></html>"""
    client = StubClient([
        ProbeResponse(200, {"content-type": "text/html"}, document),
    ])
    result = probe_source("https://structured.example/products/chatgpt", client=client)
    assert result.detected_platform == "schema_org"
    assert result.source_url == "https://structured.example/products/chatgpt"
    assert result.product_count == 1


def test_detector_finds_schema_org_product_through_same_origin_sitemap():
    sitemap = b"""<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url><loc>https://structured.example/products/chatgpt</loc></url>
    <url><loc>https://other.example/products/ignored</loc></url>
    </urlset>"""
    product = b"""<script type="application/ld+json">
    {"@graph":[{"@type":"Product","name":"ChatGPT Plus"}]}
    </script>"""
    client = StubClient([
        ProbeResponse(200, {"content-type": "text/html"}, b"<html></html>"),
        ProbeResponse(404, {}, b""),
        ProbeResponse(404, {}, b""),
        ProbeResponse(404, {}, b""),
        ProbeResponse(200, {"content-type": "application/xml"}, sitemap),
        ProbeResponse(200, {"content-type": "text/html"}, product),
    ])
    result = probe_source("https://structured.example", client=client)
    assert result.detected_platform == "schema_org"
    assert result.source_url == result.source_key == "https://structured.example"


def test_detector_recognizes_direct_nonstandard_sitemap_entry():
    sitemap = b"""<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url><loc>https://structured.example/products/chatgpt</loc></url>
    </urlset>"""
    product = b"""<script type="application/ld+json">
    {"@type":"Product","name":"ChatGPT Plus"}
    </script>"""
    client = StubClient([
        ProbeResponse(200, {"content-type": "application/xml"}, sitemap),
        ProbeResponse(404, {}, b""),
        ProbeResponse(404, {}, b""),
        ProbeResponse(404, {}, b""),
        ProbeResponse(200, {"content-type": "text/html"}, product),
    ])
    result = probe_source("https://structured.example/product-sitemap.xml", client=client)
    assert result.detected_platform == "schema_org"
    assert result.source_url == result.source_key == "https://structured.example/product-sitemap.xml"
    assert result.product_count == 1


@pytest.mark.parametrize(
    "address",
    [
        "10.0.0.1",
        "127.0.0.1",
        "169.254.1.1",
        "192.0.2.1",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fe80::1",
        "fd00::1",
        "2001:db8::1",
        "ff02::1",
    ],
)
def test_detector_rejects_non_public_ipv4_and_ipv6_addresses(address):
    client = PinnedHTTPSClient(resolver=lambda *_args, **_kwargs: [
        (socket.AF_INET6 if ":" in address else socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 443)),
    ])
    with pytest.raises(ValueError, match="non-public"):
        client._public_addresses("example.test")


def test_detector_rejects_non_443_ports():
    client = PinnedHTTPSClient()
    with pytest.raises(ValueError, match="port 443"):
        client.normalize_url("https://example.test:8443")


def test_validated_ip_is_used_for_the_actual_connection():
    connected = []
    server_names = []

    class FakeSocket:
        def settimeout(self, _timeout):
            pass

        def sendall(self, _request):
            pass

        def makefile(self, *_args, **_kwargs):
            return io.BytesIO(b"HTTP/1.1 204 No Content\r\nContent-Length: 0\r\n\r\n")

        def close(self):
            pass

    class FakeContext:
        def wrap_socket(self, raw, server_hostname):
            server_names.append(server_hostname)
            return raw

    client = PinnedHTTPSClient(
        resolver=lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
        ],
        connector=lambda address, timeout: connected.append(address) or FakeSocket(),
        ssl_context=FakeContext(),
    )
    response = client.get("https://example.com", accept="text/html")
    assert response.status == 204
    assert connected == [("93.184.216.34", 443)]
    assert server_names == ["example.com"]


def test_detector_refuses_redirects():
    class FakeSocket:
        def settimeout(self, _timeout):
            pass

        def sendall(self, _request):
            pass

        def makefile(self, *_args, **_kwargs):
            return io.BytesIO(b"HTTP/1.1 302 Found\r\nLocation: https://other.example\r\nContent-Length: 0\r\n\r\n")

        def close(self):
            pass

    class FakeContext:
        def wrap_socket(self, raw, server_hostname):
            return raw

    client = PinnedHTTPSClient(
        resolver=lambda *_args, **_kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
        connector=lambda *_args, **_kwargs: FakeSocket(),
        ssl_context=FakeContext(),
    )
    with pytest.raises(ValueError, match="redirects"):
        client.get("https://example.com", accept="text/html")


def test_detector_stops_reading_as_soon_as_streamed_body_exceeds_limit():
    body_stream = None

    class TrackingBody(io.BytesIO):
        def __init__(self, value):
            super().__init__(value)
            self.body_bytes_read = 0

        def read(self, size=-1):
            chunk = super().read(size)
            self.body_bytes_read += len(chunk)
            return chunk

    class FakeSocket:
        def settimeout(self, _timeout):
            pass

        def sendall(self, _request):
            pass

        def makefile(self, *_args, **_kwargs):
            nonlocal body_stream
            body_stream = TrackingBody(b"HTTP/1.1 200 OK\r\nContent-Type: text/plain\r\n\r\n" + b"x" * 1024)
            return body_stream

        def close(self):
            pass

    class FakeContext:
        def wrap_socket(self, raw, server_hostname):
            return raw

    client = PinnedHTTPSClient(
        resolver=lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443)),
        ],
        connector=lambda *_args, **_kwargs: FakeSocket(),
        ssl_context=FakeContext(),
        max_task_bytes=8,
    )
    with pytest.raises(ValueError, match="size limit"):
        client.get("https://example.com", accept="text/plain")
    assert body_stream is not None
    assert body_stream.body_bytes_read == 9


def test_detector_recognizes_wzyp_shop_url():
    client = StubClient([])
    result = probe_source("https://wzyp.cn/shop/5FEQFLQO", client=client)
    assert result.detected_platform == "ldxp"
    assert result.source_url == "https://wzyp.cn/shop/5FEQFLQO"
    assert result.source_key == "5feqflqo"


def test_detector_recognizes_ldxp_item_and_resolves_shop():
    client = StubClient([
        response({
            "code": 1,
            "data": {
                "goods_key": "88agpi",
                "name": "GP Plus Codex",
                "user": {
                    "token": "KFLA",
                    "nickname": "橘子Ai源头",
                },
            },
        }),
    ])
    result = probe_source("https://wzyp.cn/item/88agpi", client=client)
    assert result.detected_platform == "ldxp"
    assert result.source_url == "https://wzyp.cn/shop/KFLA"
    assert result.source_key == "kfla"
    assert result.shop_name == "橘子Ai源头"


def test_detector_rejects_invalid_ldxp_item():
    client = StubClient([
        response({"code": 0, "msg": "商品不存在"}),
    ])
    with pytest.raises(ValueError, match="not a valid LDXP item"):
        probe_source("https://wzyp.cn/item/invalid_item", client=client)


