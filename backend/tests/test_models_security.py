"""Isolation and request pinning, using only the local application and mocked upstream I/O."""

import asyncio
import base64
import hashlib
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from model_service import (
    CONNECT,
    MODELS,
    START,
    choice,
    choose,
    link,
    model_service,
    personal,
    token,
)
from oip.ai import accounts, oauth, transport
from oip.ai.settings import Denied
from oip.db import (
    ModelAccount,
    ModelAuthorization,
    ModelConnection,
    Session,
    User,
    now,
    uid,
)
from sqlalchemy import delete, select, update
from test_api import client, register
from test_chat import talk

__all__ = ["model_service"]


@pytest.mark.parametrize(
    "address",
    [
        "http://service.example.org/v1",
        "https://service.example.org:80/v1",
        "https://u:p@service.example.org",
        "https://service.example.org/v1?x=1",
        "https://service.example.org/v1#x",
        "https://localhost/",
        "https://x.local/",
        "https://127.0.0.1",
        "https://10.2.3.4/v1",
        "https://192.168.1.1",
        "https://172.17.0.2",
        "https://100.100.100.200",
        "https://169.254.169.254/",
        "https://0.0.0.0/",
        "https://[::1]",
        "https://[::ffff:127.0.0.1]/v1",
        "https://[64:ff9b::a00:1]",
        "https://[fe80::1%25eth0]",
        "https://224.0.0.1",
        "https://172.16.0.5:443/v1",
        "https://db.mysql.region.rds.aliyuncs.com/v1",
        "https://host.docker.internal",
        "https://service.example.org/%2e%2e/",
        "https://service.example.org/v1/../other",
        "https://service.example.org\\bad",
        "https://service.example.org:443@evil.example.org/",
        "https://0x7f000001",
        "https://127.1",
        "https://2130706433",
        "https://localhost./v1",
    ],
)
def test_local_networks_never_accepted(address):
    with pytest.raises(Denied):
        transport.custom_base(address)


async def test_dns_validation_pins_each_connection(model_service):
    mock = model_service
    address = "https://service.example.org/v1"
    async with client() as c:
        await register(c)
        data = personal("custom", token(), "example-chat", address=address)
        for forbidden in (
            "127.0.0.1",
            "fd00::1",
            "100.100.100.200",
            "172.20.0.3",
            "::ffff:10.0.0.4",
        ):
            mock.addresses = ["93.184.216.34", forbidden]
            assert (await c.post(CONNECT, json=data)).status_code == 400
        assert not mock.requests
        mock.addresses = ["93.184.216.34"]
        mock.catalog = lambda request: httpx.Response(
            302, headers={"Location": "https://127.0.0.1/"}
        )
        assert (await c.post(CONNECT, json=data)).status_code == 400
        assert len(mock.requests) == 1
        mock.catalog = None
        resp = await c.post(CONNECT, json=data)
        assert resp.status_code == 200
        await choose(c, choice(resp.json()["connections"][0]))
        assert mock.requests[-1].url.host == mock.addresses[0]
        assert mock.requests[-1].extensions["sni_hostname"] == "service.example.org"
        mock.addresses = ["127.0.0.1"]
        assert (await talk(c))[1][-1]["reason"] == "unsafe_address"
        assert not mock.posts
        assert not (await c.get(MODELS)).json()["available"]


async def test_rebinding_after_lookup_does_not_change_connection(
    model_service, monkeypatch
):
    called = []

    async def resolve(host):
        called.append(host)
        return ["93.184.216.34"] if len(called) == 1 else ["127.0.0.1"]

    monkeypatch.setattr(transport, "resolve", resolve)
    async with client() as c:
        await register(c)
        await link(
            c,
            "custom",
            model="example-chat",
            address="https://service.example.org/v1/chat/completions",
        )
        assert called == ["service.example.org"]
        request = model_service.requests[0]
        assert str(request.url) == "https://93.184.216.34/v1/models"
        assert (
            request.headers["host"] == request.extensions["sni_hostname"] == called[0]
        )


async def start(c):
    r = await c.post(START, json={})
    assert r.status_code == 200
    assert (
        "samesite=lax" in r.headers["set-cookie"].lower()
        and "httponly" in r.headers["set-cookie"].lower()
    )
    target = urlsplit(r.json()["url"])
    assert (
        target.netloc == "openrouter.ai"
        and target.path == "/auth"
        and target.scheme == "https"
    )
    query = {k: v[0] for k, v in parse_qs(target.query).items()}
    assert query["callback_url"] == "http://localhost" + oauth.CALLBACK
    assert query["code_challenge_method"] == "S256" and "code_verifier" not in query
    return query


def callback(flow):
    return oauth.CALLBACK + "?code=" + token() + "&state=" + flow["state"]


async def test_oauth_pkce_bound_to_login_expires_and_cannot_replay(
    model_service, caplog
):
    mock = model_service
    async with client() as c, client() as other:
        await register(c)
        await register(other)
        flow = await start(c)
        wrong = callback({"state": token()})
        assert "expired" in (await c.get(wrong)).headers["location"]
        assert not mock.requests
        flow = await start(c)
        url = callback(flow)
        assert "expired" in (await other.get(url)).headers["location"]
        other.cookies.set(oauth.COOKIE, c.cookies[oauth.COOKIE], path=oauth.CALLBACK)
        assert "expired" in (await other.get(url)).headers["location"]
        assert not mock.requests and not (await other.get(MODELS)).json()["connections"]
        async with Session.begin() as db:
            await db.execute(
                update(ModelAuthorization).values(expires=now() - timedelta(seconds=1))
            )
        assert "expired" in (await c.get(url)).headers["location"]
        assert not mock.requests
        flow = await start(c)
        url = callback(flow)
        async with Session() as db:
            row = await db.scalar(
                select(ModelAuthorization).where(
                    ModelAuthorization.state_hash == oauth.digest(flow["state"])
                )
            )
            assert now() < row.expires < now() + timedelta(minutes=6)
        browser = c.cookies[oauth.COOKIE]
        # Simulate real cross-site callback. A Strict login cookie is absent.
        async with client() as redirect:
            redirect.cookies.set(oauth.COOKIE, browser, path=oauth.CALLBACK)
            success = await redirect.get(url)
        assert (
            success.status_code == 303
            and success.headers["location"] == "/?model_connect=connected"
        )
        assert success.headers["referrer-policy"] == "no-referrer"
        assert "expired" in (await c.get(url)).headers["location"]
        exchange, listing = mock.requests
        assert (
            exchange.url.path == "/api/v1/auth/keys"
            and "authorization" not in exchange.headers
        )
        data = json.loads(exchange.content)
        verifier = data["code_verifier"]
        digest = hashlib.sha256(verifier.encode()).digest()
        assert (
            base64.urlsafe_b64encode(digest).decode().rstrip("=")
            == flow["code_challenge"]
        )
        assert verifier not in row.verifier and verifier not in json.dumps(flow)
        assert data["code_challenge_method"] == "S256"
        assert (
            listing.url.path == "/api/v1/models/user"
            and listing.headers["authorization"] == "Bearer " + mock.oauth
        )
        visible = await c.get(MODELS)
        assert visible.json()["connections"][0]["suffix"] == mock.oauth[-4:]
        assert not (await other.get(MODELS)).json()["connections"]
        assert not mock.posts
        for secret in (mock.oauth, verifier):
            assert (
                secret not in caplog.text
                and secret not in visible.text
                and secret not in success.text
            )


async def test_oauth_race_and_logged_out_session(model_service):
    async with client() as c:
        await register(c)
        flow = await start(c)
        url = callback(flow)
        answers = await asyncio.gather(c.get(url), c.get(url))
        assert sorted(r.headers["location"].rsplit("=", 1)[1] for r in answers) == [
            "connected",
            "expired",
        ]
        assert len(model_service.requests) == 2
        active = (await c.get(MODELS)).json()["connections"][0]
        assert (
            await c.post(CONNECT + "/" + active["id"] + "/delete", json={})
        ).status_code == 200
        flow = await start(c)
        assert (await c.post("/api/auth/logout", json={})).is_success
        assert "expired" in (await c.get(callback(flow))).headers["location"]
        assert len(model_service.requests) == 2


async def test_account_delete_removes_own_connections(model_service):
    owner = uid()
    async with Session.begin() as db:
        db.add(User(id=owner, username=uid(), password_hash=""))
    ident = await accounts.store(owner, "openai", token())
    async with Session.begin() as db:
        assert await db.get(ModelConnection, ident)
        await db.execute(delete(User).where(User.id == owner))
    async with Session() as db:
        assert not await db.get(ModelConnection, ident) and not await db.get(
            ModelAccount, owner
        )


@pytest.mark.parametrize("bad_name", [False, True])
async def test_custom_verifies_tls_identity_at_the_pinned_ip(
    tmp_path, monkeypatch, bad_name
):
    import ssl

    import httpcore
    from test_host_mail_synthetic import server_cert

    domain = "client.example.org"
    identity = "unrelated.example.org" if bad_name else domain
    context, pem = server_cert(tmp_path, dns=identity)
    tls_hosts, targets, authorities, lookups = [], [], [], []
    context.set_servername_callback(lambda sock, name, ctx: tls_hosts.append(name))

    async def respond(reader, writer):
        try:
            request = await reader.readuntil(b"\r\n\r\n")
            authorities.append(
                next(
                    line[6:]
                    for line in request.split(b"\r\n")
                    if line.lower().startswith(b"host: ")
                )
            )
            body = b'{"data":[{"id":"local-test"}]}'
            writer.write(
                b"HTTP/1.1 200 OK\r\nConnection: close\r\nContent-Length: "
                + str(len(body)).encode()
                + b"\r\n\r\n"
                + body
            )
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async def resolve(host):
        lookups.append(host)
        return ["93.184.216.34"] if len(lookups) == 1 else ["127.0.0.1"]

    original = httpcore.AnyIOBackend.connect_tcp

    async def dial(self, host, port, **options):
        targets.append((host, port))
        # Route only the already chosen TCP destination to the local
        # fixture. httpcore performs the actual TLS handshake and HTTP.
        return await original(self, "127.0.0.1", local_port, **options)

    def connect():
        return httpx.AsyncClient(
            verify=ssl.create_default_context(cafile=pem), trust_env=False
        )

    monkeypatch.setattr(transport, "client", connect)
    monkeypatch.setattr(transport, "resolve", resolve)
    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", dial)
    server = await asyncio.start_server(respond, "127.0.0.1", 0, ssl=context)
    local_port = server.sockets[0].getsockname()[1]
    async with server:
        inquiry = transport.discover(
            "custom", "https://" + domain + "/v1", token(), "local-test"
        )
        if bad_name:
            with pytest.raises(Denied, match="certificate"):
                await inquiry
            assert not authorities
        else:
            assert await inquiry == (["local-test"], True)
            assert authorities == [domain.encode()]
        assert targets == [("93.184.216.34", 443)]
        assert tls_hosts == [domain] and lookups == [domain]


def test_reject_known_site_and_database_names(monkeypatch):
    monkeypatch.setenv("OIP_DB_HOST", "database.example.org")
    monkeypatch.setenv("OIP_PUBLIC_URL", "https://site.example.org")
    for name in ["database.example.org", "SITE.example.org"]:
        with pytest.raises(Denied, match="unsafe_address"):
            transport.custom_base(f"https://{name}/v1")
