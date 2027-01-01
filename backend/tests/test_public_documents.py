"""Unauthenticated legal pages are complete HTML in both ASGI and Nginx."""

import http.client
import ssl
import struct

import pytest
from oip.config import ROOT
from test_api import client
from test_deployment_synthetic import nginx

PAGES = ("privacy", "terms")


def check_page(path, content):
    expected = ROOT / "web" / (path + ".html")
    assert content == expected.read_bytes()
    document = content.decode("utf-8")
    assert 'class="plain publicDoc" id="zh" lang="zh-CN"' in document
    assert 'class="plain publicDoc" id="en" lang="en"' in document
    assert document.count("<section>") >= (22 if path == "privacy" else 14)
    assert document.count("<time ") == 2
    if path == "privacy":
        assert document.count('datetime="2027-01-02"') == 2
        assert "openfinarena.com" not in document and "Wikimedia" not in document
        for text in (
            "Sign in with Google",
            "we request openid and email",
            "We do not request your Google profile",
            "verified email for sign-in and account notifications",
            "we do not read Gmail messages",
            "Google 登录",
            "申请 openid 和 email 权限",
            "不获取 Google 个人资料",
            "用于登录和账户通知",
            "账号编号（sub）",
            "不读取 Gmail 邮件",
            "unpublished official code",
            "last four characters",
            "未公开的官方策略代码",
            "加密后保存，只显示末四位",
            "OpenRouter",
            "serve the institution logos on our home page from this site",
            "机构标识从本站加载",
            "eight-digit public UID",
            "论坛个人资料中显示公开 UID",
            "Deleting your data",
            "删除数据",
        ):
            assert text in document
    else:
        for text in (
            "Simulation only",
            "只有模拟",
            "Acceptable use",
            "使用规范",
            "服务调整",
        ):
            assert text in document


async def test_public_home_and_documents_without_session():
    async with client() as c:
        home = await c.get("/")
        assert home.status_code == 200
        assert "© 2027 OpenInvestPilot." in home.text
        assert 'href="/privacy"' in home.text and 'href="/terms"' in home.text
        assert "量化投资策略" in home.text and "historical backtests" in home.text
        for path in PAGES:
            response = await c.get("/" + path)
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/html")
            assert "set-cookie" not in response.headers
            assert response.headers["x-content-type-options"] == "nosniff"
            check_page(path, response.content)
            empty = await c.head("/" + path)
            assert empty.status_code == 200 and not empty.content
            assert int(empty.headers["content-length"]) == len(response.content)
        assert (await c.get("/api/me")).status_code == 401


@pytest.mark.parametrize("tls", [False, True])
def test_standalone_nginx_document_routes(tmp_path, tls):
    with nginx(tmp_path, tls) as (plain, secure):
        if tls:
            context = ssl.create_default_context(cafile=str(tmp_path / "fullchain.pem"))
            conn = http.client.HTTPSConnection(
                "127.0.0.1", secure, timeout=5, context=context
            )
        else:
            conn = http.client.HTTPConnection("127.0.0.1", plain, timeout=5)
        try:
            for path in ("", "privacy", "terms"):
                conn.request("GET", "/" + path, headers={"Host": "openinvestpilot.ai"})
                response = conn.getresponse()
                assert response.status == 200
                assert response.headers["content-type"].startswith("text/html")
                content = response.read()
                if path:
                    check_page(path, content)
                else:
                    assert content == (ROOT / "index.html").read_bytes()
                    assert b'href="/privacy"' in content
            for path in (
                "/favicon.ico",
                "/apple-touch-icon.png",
                "/robots.txt",
                "/web/share.png",
                "/broken/path",
            ):
                conn.request("GET", path, headers={"Host": "openinvestpilot.ai"})
                response = conn.getresponse()
                assert response.headers["X-Frame-Options"] == "DENY"
                if path == "/broken/path":
                    assert response.status == 404
                    assert response.headers["content-type"].startswith("text/html")
                    assert response.read() == (ROOT / "web/404.html").read_bytes()
                else:
                    assert response.status == 200
                    assert (
                        response.read()
                        == (ROOT / "web" / path.split("/")[-1]).read_bytes()
                    )
        finally:
            conn.close()


async def test_search_and_share_metadata_and_not_found():
    async with client() as c:
        for path in ("", *PAGES):
            text = (await c.get("/" + path)).text
            assert '<meta name="description" content="' in text and 'data-zh="' in text
            assert (
                '<meta property="og:url" content="https://openinvestpilot.ai/'
                + path
                + '">'
                in text
            )
            assert 'name="twitter:card" content="summary_large_image"' in text
            assert text.count('content="https://openinvestpilot.ai/web/share.png"') == 2
            assert 'rel="apple-touch-icon" href="/apple-touch-icon.png"' in text
            assert 'href="/favicon.ico"' in text
        assert "Disallow: /api/" in (await c.get("/robots.txt")).text
        for path, size in (
            ("/web/share.png", (1200, 630)),
            ("/apple-touch-icon.png", (180, 180)),
        ):
            image = await c.get(path)
            assert image.headers["content-type"] == "image/png"
            assert struct.unpack_from(">II", image.content, 16) == size
        ico = (await c.get("/favicon.ico")).content
        assert struct.unpack_from("<HHH", ico) == (0, 1, 3)
        assert [ico[6 + i * 16] for i in range(3)] == [16, 32, 48]
        for path in ("/not-found/subpath", "/web/404.html"):
            response = await c.get(path)
            assert response.status_code == 404
            assert (
                'href="/">返回首页' in response.text
                and 'href="/">Back to home' in response.text
            )
            assert (await c.head(path)).status_code == 404
        response = await c.get("/api/does-not-exist")
        assert (
            response.status_code == 404
            and "html" not in response.headers["content-type"]
        )
