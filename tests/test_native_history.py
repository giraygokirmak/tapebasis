"""Hermetic TradingView chart protocol and native history regressions."""
from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import pytest

from tapebasis.providers.tradingview import native


class _Socket:
    """Return prepared websocket packets and record every outbound frame."""

    def __init__(self, packets):
        self.packets = iter(packets)
        self.sent = []
        self.closed = False

    def send(self, frame):
        """Record protocol commands and echoed heartbeat payloads."""
        self.sent.append(frame)

    def recv(self):
        """Supply the next packet, then simulate a quiet connection."""
        try:
            return next(self.packets)
        except StopIteration:
            raise TimeoutError("quiet")

    def close(self):
        """Record that the native reader released the connection."""
        self.closed = True


def _message(method, params):
    """Encode one message using TradingView's length-delimited wire format."""
    payload = json.dumps({"m": method, "p": params}, separators=(",", ":"))
    return f"~m~{len(payload.encode('utf-8'))}~m~{payload}"


def _install(monkeypatch, socket):
    """Install a fake websocket module for one blocking native read."""
    monkeypatch.setitem(sys.modules, "websocket", SimpleNamespace(
        create_connection=lambda *args, **kwargs: socket,
    ))
    monkeypatch.setattr(native, "_token", lambda prefix="cs": prefix)


def test_chart_frames_resolve_the_qualified_symbol_and_accumulate_ohlcv(monkeypatch):
    """Length-delimited messages, heartbeats and deltas make one native history."""
    ticker = "NASDAQ:AAPL"
    resolved = _message("symbol_resolved", [
        "cs", "sds_sym", {"pro_name": ticker, "description": "Café ~m~12~m~ text"},
    ])
    initial = _message("timescale_update", ["cs", {
        "unrelated_series": {"s": [{"i": 0, "v": [1, 9, 9, 9, 9, 9]}]},
        "sds": {"s": [
            {"i": 0, "v": [1700000100, 10.0, 13.0, 9.0, 12.0, 1000]},
            {"i": 1, "v": [1700086500, 12.0, 14.0, 11.0, 13.0, 1100]},
        ]},
    }])
    delta_and_done = (
        _message("timescale_update", ["cs", {"sds": {"s": [
            {"i": 1, "v": [1700086500, 12.0, 15.0, 11.0, 14.0, 1200]},
            {"i": 2, "v": [1700172900, 14.0, 16.0, 13.0, 15.0, 1300]},
        ]}}])
        + _message("series_completed", ["cs", "sds", "streaming", "s1"])
    )
    socket = _Socket(["~h~17" + resolved + initial, delta_and_done])
    _install(monkeypatch, socket)

    rows = native._history_blocking(ticker, "1d", 3, 2.0)

    commands = [json.loads(frame.split("~m~", 2)[2]) for frame in socket.sent
                if not frame.startswith("~h~")]
    resolved_command = next(item for item in commands if item["m"] == "resolve_symbol")
    assert resolved_command["p"][:2] == ["cs", "sds_sym"]
    assert resolved_command["p"][2].startswith("=")
    definition = json.loads(resolved_command["p"][2][1:])
    assert definition == {
        "symbol": ticker,
        "adjustment": "splits",
        "session": "regular",
    }
    assert socket.sent[4] == "~h~17"
    assert rows == [
        {"timestamp": 1700000100, "open": 10.0, "high": 13.0,
         "low": 9.0, "close": 12.0, "volume": 1000},
        {"timestamp": 1700086500, "open": 12.0, "high": 15.0,
         "low": 11.0, "close": 14.0, "volume": 1200},
        {"timestamp": 1700172900, "open": 14.0, "high": 16.0,
         "low": 13.0, "close": 15.0, "volume": 1300},
    ]
    assert socket.closed


def test_unrelated_series_completion_cannot_finish_requested_history(monkeypatch):
    """Only the requested session and series terminate a native chart read."""
    unrelated = _message("series_completed", ["other", "other", "streaming", "s1"])
    update = _message("timescale_update", ["cs", {"sds": {"s": [
        {"i": 0, "v": [1700000100, 10.0, 13.0, 9.0, 12.0, 1000]},
    ]}}])
    wrong_session = _message("series_completed", ["cs", "other", "streaming", "s1"])
    complete = _message("series_completed", ["cs", "sds", "streaming", "s1"])
    socket = _Socket([unrelated + update + wrong_session + complete])
    _install(monkeypatch, socket)

    assert native._history_blocking("NASDAQ:AAPL", "1d", 1, 2.0) == [{
        "timestamp": 1700000100, "open": 10.0, "high": 13.0,
        "low": 9.0, "close": 12.0, "volume": 1000,
    }]
    assert socket.closed


def test_chart_parser_rejects_malformed_json_instead_of_waiting(monkeypatch):
    """Malformed native framing is visible instead of becoming a silent timeout."""
    socket = _Socket(["~m~80~m~{\"m\":\"series_completed\""])
    _install(monkeypatch, socket)

    with pytest.raises(ConnectionError, match="incomplete frame"):
        native._history_blocking("NASDAQ:AAPL", "1d", 3, 2.0)
    assert socket.closed


def test_chart_symbol_error_closes_and_raises_the_native_typed_error(monkeypatch):
    """A matching chart symbol refusal retains its native typed error."""
    socket = _Socket([_message("symbol_error", ["cs", "sds_sym", "invalid symbol"])])
    _install(monkeypatch, socket)

    with pytest.raises(native.SymbolNotFound, match="invalid symbol"):
        native._history_blocking("NASDAQ:NOPE", "1d", 3, 2.0)
    assert socket.closed


@pytest.mark.asyncio
async def test_invalid_symbol_remains_symbol_not_found(monkeypatch):
    """An upstream symbol refusal is never reclassified as IP throttling."""
    error = native.SymbolNotFound("NASDAQ:NOPE: ['cs', 'sds_sym', 'invalid symbol']")
    paced = SimpleNamespace(
        cache_get=lambda *args, **kwargs: None,
        cache_set=lambda *args, **kwargs: None,
    )

    async def no_wait():
        return None

    async def reject(*args, **kwargs):
        raise error

    async def direct(_provider, operation):
        return await operation()

    paced.wait_turn = no_wait
    monkeypatch.setattr(native, "limiter", lambda _provider: paced)
    monkeypatch.setattr(native.blocking_pool, "run", reject)
    monkeypatch.setattr(native, "call", direct)

    with pytest.raises(native.SymbolNotFound) as caught:
        await native.history("NASDAQ:NOPE", period="1mo", interval="1d")
    assert caught.value is error
