"""Only invented declarations, fields and dummy paths are used in these checks."""

from types import SimpleNamespace

import pytest
from oip.api import chat
from oip.editing import check_code
from oip.engine.bundle import load
from oip.expressions import OPERATORS, validate_runtime
from oip.strategy import check_params
from oip.worker import once
from test_api import client, register
from test_chat import Model, fenced, talk

HEADER = """from aqtrader import Strategy, FactorSpec
class Demo(Strategy):
"""


def program(declaration="", statement="pass"):
    return (
        HEADER
        + f"    {declaration}\n    def on_rebalance(self, dt):\n        {statement}\n"
    )


@pytest.mark.parametrize(
    "value",
    [
        "close.real",
        "close[0]",
        "close.__class__",
        "x for x in close",
        "[x for x in close]",
        "(lambda x: x)(close)",
        "open('file')",
        "__import__('os')",
        "file.npy",
        "/tmp/hidden",
        "../sample",
        "unknown",
        "getattr(close, 'ndim')",
        "rank(close, axis=0)",
        "np.log(close)",
        "log(*close)",
        "1 if close else 2",
        "1e999",
        "2 ** 1000000000",
        "2 ** (-1)",
        "True",
        "None",
        "...",
        "close; print(0)",
        "close # hidden",
        "close // volume",
        "close and volume",
        "close @ volume",
        "'close'",
        "close\n",
        "rank",
        "rank([close])",
    ],
)
def test_reject_expression(value):
    with pytest.raises(ValueError, match="Line 3"):
        check_code(program(f"factors = (FactorSpec(expr={value!r}),)"))


@pytest.mark.parametrize(
    "declaration",
    [
        'factors = ("sample.py",)',
        'factors = (FactorSpec("test.npy"),)',
        'factors = (FactorSpec(source="sample.py"),)',
        'factors = (FactorSpec(expr="close", source=None),)',
        'factors = (FactorSpec(expr="close", name="../file"),)',
        'factors = (FactorSpec(expr="close", weight=unknown),)',
        "factors = (FactorSpec(**args),)",
        'factors = (FactorSpec(expr=f"close"),)',
        'factors = (FactorSpec(expr="cl" + "ose"),)',
        'factors = (FactorSpec(expr="cl" "ose"),)',
        "factors = (FactorSpec(expr=value),)",
        'factors = [FactorSpec(expr="close")]',
        "factors = tuple()",
        'required_fields = ("close","unknown")',
        'required_fields = ("../prices",)',
        'required_fields = (f"close",)',
        'required_fields = tuple("close")',
        "other = FactorSpec",
        "factors = other = ()",
        "def factors(self): return ()",
        "def _configure_runtime(self): pass",
        "def _dispatch_cross_section(self): pass",
    ],
)
def test_dependencies_only_in_literals(declaration):
    with pytest.raises(ValueError):
        check_code(program(declaration))


@pytest.mark.parametrize(
    "statement",
    [
        'self.factors = ("path",)',
        'self.required_fields = ("close",)',
        'self.data.get_field("close")',
        "self.get_field(field=name)",
        'self.get_field("unknown")',
        'self.get_field("../sample")',
        'self.get_field("close", **overrides)',
        "lookup = self.get_field",
        'self.get_field("close", field="unknown")',
        'getattr(self,"get_field")',
        'getattr(self, "factors")',
        'getattr(self.data, "set_cursor")',
        "self._engine = 1",
        "self._current_date = dt",
        "self._data_view = dt",
        "self._all_dates = []",
        'self.data.set_cursor("2000-01-01")',
        "super().__init__(factors=())",
        "init = super().__init__",
        "self._dispatch_order(None)",
        "alias = FactorSpec",
        'x = FactorSpec(expr="close")',
    ],
)
def test_no_indirect_dependencies(statement):
    with pytest.raises(ValueError):
        check_code(program(statement=statement))


def test_aliases_and_public_members():
    code = program(
        'factors = (FactorSpec(name="test", expr="where(high > low, close + 11, 0)"),)',
        "combine_weighted(self.get_factors())",
    ).replace("Strategy, FactorSpec", "Strategy, FactorSpec, combine_weighted")
    assert check_code(code)[0] == "cross"
    for name in ("combine_rank", "combine_zscore"):
        check_code(code.replace("combine_weighted", name))
    check_code(
        program('required_fields = ("close",)', 'self.get_field("close", lookback=2)')
    )
    check_code(
        code.replace("FactorSpec,", "FactorSpec as Item,").replace(
            "FactorSpec(", "Item("
        )
    )
    alt = code.replace("FactorSpec,", "FactorSpec as Item,").replace(
        "FactorSpec(", "Item("
    )
    with pytest.raises(ValueError):
        check_code(alt.replace("expr=", "source="))
    with pytest.raises(ValueError):
        check_code("import aqtrader as aq\n" + program(statement="f = aq.FactorSpec"))
    for callback in [
        "on_bar(self, bar)",
        "on_bars(self, bars, day, tick)",
        "on_cross_section(self, day, tick)",
    ]:
        check_code(code.replace("on_rebalance(self, dt)", callback))
    for key in ("__dict__", "required_fields", "factors", "_engine", "get_field"):
        with pytest.raises(ValueError):
            check_params({key: [1, 2]}, {key: 1})


def test_disallow_files_on_runtime_instance():
    aq = load()
    from aqtrader.strategy.factors import _build_expr_namespace

    ns = _build_expr_namespace()
    assert all(callable(ns.get(k)) for k in OPERATORS)
    strategy = SimpleNamespace(
        required_fields=("close",), factors=(aq.FactorSpec(expr="close"),)
    )
    validate_runtime(strategy, "AShare")
    for value in (
        "sample.py",
        aq.FactorSpec(source="sample.npy"),
        aq.FactorSpec(expr="close[1]"),
    ):
        strategy.factors = (value,)
        with pytest.raises(ValueError):
            validate_runtime(strategy, "AShare")


async def test_repair_and_etf_wizard(monkeypatch):
    bad = program('factors = (FactorSpec(expr="close[1]"),)')
    new = '"""Demo\nETF basket\nmarket: AShareETF\n"""\n' + program(
        'universe = "liquid"'
    )
    model = Model(monkeypatch, fenced(bad), fenced(new))
    async with client() as c:
        await register(c)
        reply, events = await talk(c)
        assert reply.is_success
        assert any(e["type"] == "fixing" for e in events)
        assert events[-2]["code"] == new and events[-2]["market"] == "AShareETF"
        system = model.seen[0]["messages"][0]["content"]
        for word in (
            "aqtrader.Strategy",
            "AShareETF",
            "FactorSpec",
            "on_bars",
            "self.get_field",
            "self.history",
            "Minimal example",
        ):
            assert word in system
        assert "akquant" not in system.lower()
        assert (
            await c.post("/api/strategies", json={"code": bad, "name": "Test"})
        ).status_code == 400
        settings = (await c.get("/api/studio")).json()["markets"]
        assert "liquid" in settings["AShareETF"]["universes"]
        body = {
            "market": "AShareETF",
            "kind": "cross",
            "universe": "liquid",
            "pool": [],
            "constraints": "Example",
            "template_only": True,
        }
        for invalid in (
            {"kind": "time"},
            {"universe": "CSI300"},
            {"pool": ["sz.000001"]},
        ):
            assert (
                await c.post("/api/generations", json=body | invalid)
            ).status_code == 400
        queued = await c.post("/api/generations", json=body)
        assert queued.status_code == 202
        assert (await c.get("/api/tasks")).json()["items"][0]["kind"] == "generate"
        assert await once()
        made = (await c.get("/api/generations/" + queued.json()["id"])).json()
        assert made["status"] == "succeeded"
        assert await once()
        v = (await c.get("/api/strategies/" + made["project_id"])).json()
        assert v["market"] == "AShareETF" and v["universe"] == "liquid"
        assert v["latest"]["status"] == "succeeded" and v["source_id"] is None
        assert v["params"] == {"count": 1}
        assert chat.inspect(new, None)[0]["market"] == "AShareETF"
