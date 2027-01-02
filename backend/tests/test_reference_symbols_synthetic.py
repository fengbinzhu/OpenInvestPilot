"""A comparison must retain the exact same columns across all cutoff runs."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pytest
from oip.data import feeds
from oip.data.reference import reference_view, symbol_count

END = "2025-03-04"


@pytest.fixture
def expanded(tmp_path, monkeypatch):
    root = tmp_path / "inputs"
    monkeypatch.setenv("OIP_DATA_DIR", str(root))
    for market in feeds.MARKETS:
        cache = feeds.cache(market)
        (cache / "meta").mkdir(parents=True)
        (cache / "dailyK_adjusted").mkdir()
        (cache.parent / "raw").mkdir()
        prices = np.array(
            [
                [1, np.nan, np.nan, np.nan, np.nan],
                [2, 4, np.nan, np.nan, np.nan],
                [3, 5, 7, 10, np.nan],
            ]
        )
        if market == "AShareETF":
            prices[0, 2:4] = [6, 8]
        np.save(cache / "dailyK_adjusted/close.npy", prices)
        dates = "date\n2025-03-03\n2025-03-04\n2025-03-05\n"
        (cache / "meta/date.csv").write_text(dates)
        feeds.calendar_path(market).write_text(dates)
        feeds.manifest(market).write_text(
            json.dumps({"last_date": "2025-03-05", "n_symbol": 4, "capacity_symbol": 5})
        )
        (cache / "meta/symbol.csv").write_bytes(b"symbol\r\nA\r\nB\r\nC\r\nD\r\n")
    return root


def test_audit_projection_preserves_rows_ids_and_source(expanded, monkeypatch):
    before = feeds.read_feeds()
    cache = feeds.cache("AShare")
    quotes = cache / "dailyK_adjusted/close.npy"
    symbols = (cache / "meta/symbol.csv").read_bytes()
    with TemporaryDirectory() as tmp:
        view = Path(tmp)
        assert reference_view(view, END) == {"AShare": 2, "AShareETF": 0}
        with monkeypatch.context() as projected:
            projected.setenv("OIP_DATA_DIR", tmp)
            ref = feeds.cache("AShare")
            assert (ref / "meta/symbol.csv").read_bytes() == b"symbol\r\nA\r\nB\r\n"
            assert (ref / "dailyK_adjusted/close.npy").samefile(quotes)
            assert feeds.calendar("AShare")[-1] == "2025-03-05"
            meta = json.loads(feeds.manifest("AShare").read_bytes())
            assert meta == {
                "last_date": "2025-03-05",
                "n_symbol": 2,
                "capacity_symbol": 5,
            }
            assert (
                feeds.cache("AShareETF") / "meta/symbol.csv"
            ).read_bytes() == symbols
    assert feeds.read_feeds() == before
    assert (cache / "meta/symbol.csv").read_bytes() == symbols


def test_projection_does_not_reindex_or_discard_empty_tail(expanded):
    cache = feeds.cache("AShare")
    assert symbol_count(cache, "2025-03-05", 4) == 4
    assert symbol_count(cache, END, 5) == 5
    assert symbol_count(cache, "2025-03-03", 4) == 1


def test_invalid_reference_metadata_fails_closed(expanded, tmp_path):
    cache = feeds.cache("AShare")
    for stamp in ("2025-02-28", "2025-03-06"):
        with pytest.raises(ValueError):
            symbol_count(cache, stamp, 4)
    with pytest.raises(ValueError, match="dimensions"):
        symbol_count(cache, END, 6)
    (cache / "meta/symbol.csv").write_text("symbol\nA\n")
    with pytest.raises(ValueError, match="metadata"):
        reference_view(tmp_path / "invalid", END)
