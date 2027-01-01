"""Only synthetic metadata, including results published before names were recorded."""

import json
from datetime import date
from types import SimpleNamespace

import pytest
from oip import series
from oip.alerts import changes, mail_labels
from oip.api import handlers, portfolios, wallet
from oip.data import securities
from oip.metrics import present

DAY = "2025-04-08"
CODE = "sz.123456"
NAME = "示例,甲"


@pytest.fixture
def tables(tmp_path, monkeypatch):
    monkeypatch.setenv("OIP_DATA_DIR", str(tmp_path))
    for market in securities.FILES:
        path = securities.basic_path(market)
        path.parent.mkdir(parents=True)
        path.write_text(
            'symbol,name,other\n SZ.123456 ,"示例,甲",ignore\nsh.654321,乙,ignore\nsh.000000,,ignore\n',
            encoding="utf-8-sig",
        )
    return tmp_path


@pytest.mark.parametrize("market", ["AShare", "AShareETF"])
def test_name_lookup_reload_and_fallback(tables, market):
    path = securities.basic_path(market)
    expected = {CODE: NAME}
    assert securities.resolve(market, [CODE, "sh.000000", "miss"]) == expected
    assert securities.resolve(market, [CODE.upper()]) == {CODE.upper(): NAME}
    path.write_text(f"symbol,name\n{CODE},更新\n")
    assert securities.resolve(market, [CODE]) == {CODE: "更新"}
    path.unlink()
    assert securities.resolve(market, [CODE]) == {}
    assert securities.resolve(market, [CODE], expected) == expected
    assert securities.named_items([{"symbol": CODE}], market) == [
        {"symbol": CODE, "name": ""}
    ]
    path.write_bytes(b"\xff")
    assert securities.resolve(market, [CODE]) == {}


def test_already_published_without_names(tables, monkeypatch):
    trade = {"date": DAY, "symbol": CODE, "quantity": 1000.1251}
    snapshot = {"market": "AShareETF", "names": {}}
    signal = {
        "asof": DAY,
        "items": [
            {
                "symbol": "sh.654321",
                "current_weight": 0,
                "target_weight": 0.4,
                "weight_change": 0.4,
            }
        ],
    }
    docs = {
        "snapshot": snapshot,
        "curve": [{"date": DAY}],
        "trades": [trade],
        "positions": {DAY: [trade]},
        "ledger": {DAY: {"cash": 2}},
    }
    close = SimpleNamespace(
        day=date.fromisoformat(DAY),
        series_ref="old",
        snapshot=snapshot,
        metrics={},
        signal=signal,
        cash=2,
    )
    monkeypatch.setattr(series, "read", lambda ref, kind: docs[kind])
    before = json.dumps(docs)
    result = series.payload(close)
    assert result["snapshot"]["names"] == {CODE: NAME, "sh.654321": "乙"}
    assert result["signal"]["items"][0]["name"] == "乙"
    detail = series.payload(close, day=DAY)
    assert detail["names"] == {CODE: NAME}
    assert detail["positions"][0]["quantity"] == 1000.1251
    assert detail["trades"][0]["quantity"] == 1000.1251
    assert json.dumps(docs) == before and "name" not in signal["items"][0]
    monkeypatch.setattr(handlers, "strategy_dir", lambda: tables)
    for kind, doc in docs.items():
        (tables / kind).write_text(json.dumps(doc))
    personal = SimpleNamespace(metrics={}, files={k: k for k in docs})
    assert handlers.read_result(personal, None, snapshot)["snapshot"]["names"] == {
        CODE: NAME
    }
    assert handlers.read_result(personal, DAY, snapshot)["names"] == {CODE: NAME}
    book = {"names": {}, "positions": [trade], "trades": [trade]}
    assert wallet.with_names(book)["names"] == {CODE: NAME}
    assert book["names"] == {}


def test_signal_and_digest_names(tables):
    signal = {
        "items": [
            {
                "symbol": CODE,
                "name": "",
                "current_weight": 0,
                "target_weight": 0.1,
                "weight_change": 0.1,
            },
            {
                "symbol": "sh.654321",
                "current_weight": 0.2,
                "target_weight": 0,
                "weight_change": -0.2,
            },
            {
                "symbol": "sh.999999",
                "current_weight": 0.1,
                "target_weight": 0,
                "weight_change": -0.1,
            },
        ]
    }
    assert present(signal)["items"][0]["name"] == NAME
    assert mail_labels([changes(signal)] * 2) == {
        "instruments": {"buy": [NAME], "sell": ["乙", "sh.999999"]}
    }


def test_names_respect_replay_cutoff(tables):
    longer = {
        "market": "AShare",
        "end": "2025-04-15",
        "names": {CODE: NAME, "sh.654321": "乙"},
    }
    assert securities.snapshot_names(longer, [{"symbol": CODE}], through=DAY) == {
        CODE: NAME
    }
    assert len(longer["names"]) == 2


async def test_shared_cache_follows_basic_files(tables, monkeypatch):
    headers = {}
    monkeypatch.setattr(portfolios, "request", SimpleNamespace(headers=headers))
    calls = []

    async def get(cls, id):
        calls.append(id)
        return id

    async def serve(close, day):
        return {"names": securities.resolve("AShare", [CODE])}

    monkeypatch.setattr(portfolios, "result", serve)
    db = SimpleNamespace(get=get)
    path = securities.basic_path("AShare")
    path.unlink()
    first = await portfolios.published(db, "name-test")
    assert json.loads(first.body) == {"names": {}}
    headers["if-none-match"] = first.headers["etag"]
    assert (await portfolios.published(db, "name-test")).status_code == 304
    assert len(calls) == 1
    path.write_text(f"symbol,name\n{CODE},更新\n")
    current = await portfolios.published(db, "name-test")
    assert (
        current.status_code == 200 and current.headers["etag"] != first.headers["etag"]
    )
    assert json.loads(current.body) == {"names": {CODE: "更新"}}
    assert len(calls) == 2


def test_compose_mounts_exact_name_files_read_only():
    import yaml
    from oip.config import ROOT

    services = yaml.safe_load((ROOT / "deploy/docker-compose.yml").read_text())[
        "services"
    ]
    required = {"migrate", "api", "queue", "daily", "evolve", "worker"}
    assert required <= services.keys()
    for name, service in services.items():
        mounts = [m for m in service.get("volumes", []) if isinstance(m, dict)]
        names = {m["target"]: m for m in mounts if m["target"].endswith("_basic.csv")}
        assert len(names) == (2 if name in required else 0)
        if name in required:
            for market, filename in securities.FILES.items():
                relative = f"{market}/data/raw/{filename}"
                mount = names[f"/market/{relative}"]
                assert mount["type"] == "bind" and mount["read_only"]
                assert not mount["bind"]["create_host_path"]
                assert f"/pan1/{relative}" in mount["source"]
            assert not any(
                m["target"].endswith(("/data/raw", "/data/src")) for m in mounts
            )


def test_ex_dividend_labels_are_conditional_and_shared(tables):
    names = {
        "sh.600132": ("XD重庆啤", "重庆啤酒"),
        "sh.600519": ("XD贵州茅", "贵州茅台"),
        "sh.603508": ("XD思维列", "思维列控"),
        "sh.600001": ("XD贵州茅", "贵州茅"),
        "sz.000002": ("万 科Ａ", "万科A"),
        "sz.000006": ("深振业Ａ", "深振业A"),
        "sh.600012": ("DR正常", "正常"),
        "sh.600013": ("XR样本", "样本"),
        "sh.600014": ("DRAM", "DRAM"),
        "sh.600015": ("甲XD乙", "甲XD乙"),
    }
    stock = securities.basic_path("AShare")
    stored = {symbol: pair[0] for symbol, pair in names.items()}
    expected = {symbol: pair[1] for symbol, pair in names.items()}
    stock.write_text("symbol,name\n" + "".join(f"{k},{v}\n" for k, v in stored.items()))
    items = [
        {
            "symbol": k,
            "name": v,
            "current_weight": 0,
            "target_weight": 0.1,
            "weight_change": 0.1,
        }
        for k, v in stored.items()
    ]
    book = {"positions": items[:3], "trades": items[3:], "names": stored}
    assert securities.lookup("AShare") == expected
    assert wallet.with_names(book, "AShare")["names"] == expected
    assert [row["name"] for row in present({"items": items})["items"]] == list(
        expected.values()
    )
    assert (
        mail_labels([changes({"items": items[:3]})])["instruments"]["buy"]
        == list(expected.values())[:3]
    )
    stock.unlink()
    assert wallet.with_names(book, "AShare")["names"] == expected
    assert securities.named_items(items[:1])[0]["name"] == "重庆啤酒"
    stock.write_text("symbol,name\nSH.600132,重庆新名\nSH.600519,XD贵州新\n")
    after = wallet.with_names(book, "AShare")["names"]
    assert after["sh.600132"] == "重庆新名" and after["sh.600519"] == "贵州新"
    assert stored["sh.600519"] == "XD贵州茅"
