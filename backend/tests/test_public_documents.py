"""Unauthenticated legal pages are complete HTML in both ASGI and Nginx."""

import http.client
import ssl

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
        finally:
            conn.close()
