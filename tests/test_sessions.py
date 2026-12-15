"""The session rule, and which print a provider's quote is measured against.

Two things are easy to get wrong here and both were: reading a stale price field
as "the price", and recovering a baseline from the wrong branch so a row reports
a day change against a close that belongs to a different session.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from tapebasis import sessions
from tapebasis.sessions import (
    OVERNIGHT,
    POST_MARKET,
    PRE_MARKET,
    REGULAR,
    live_print,
    market_session,
)
from tapebasis.freshness import parse_market_timestamp

EASTERN = "America/New_York"


def _et(hour: int, minute: int = 0, day: int = 12) -> datetime:
    """An instant on 2026-11-12 at a US/Eastern wall-clock time, in UTC."""
    from zoneinfo import ZoneInfo

    return datetime(2026, 11, day, hour, minute, tzinfo=ZoneInfo(EASTERN))


# ── market_session ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "moment, expected",
    [
        (_et(4, 0), PRE_MARKET),
        (_et(9, 29), PRE_MARKET),
        (_et(9, 30), REGULAR),
        (_et(12, 0), REGULAR),
        (_et(15, 59), REGULAR),
        (_et(16, 0), POST_MARKET),
        (_et(19, 59), POST_MARKET),
        (_et(20, 0), OVERNIGHT),
        (_et(23, 59), OVERNIGHT),
        (_et(0, 0), OVERNIGHT),
        (_et(3, 59), OVERNIGHT),
        (_et(4, 0), PRE_MARKET),
    ],
)
def test_session_boundaries_are_half_open(moment, expected):
    """Each boundary belongs to the session that starts there, not the one ending."""
    assert market_session(moment) == expected


def test_no_instant_means_no_session():
    """An unknown time is not guessed into a session."""
    assert market_session(None) is None


def test_current_overnight_belongs_to_one_calendar_occurrence():
    """A past evening print is not current on the following evening."""
    from tapebasis.sessions import current_session

    evening = datetime(2026, 11, 13, 1, 0, tzinfo=timezone.utc)
    next_night = datetime(2026, 11, 14, 1, 0, tzinfo=timezone.utc)
    assert current_session(evening, next_night, session_name=OVERNIGHT)[0] is None
    this_morning = datetime(2026, 11, 13, 8, 0, tzinfo=timezone.utc)
    active, _, start = current_session(evening, this_morning, session_name=OVERNIGHT)
    assert active == OVERNIGHT
    assert start == datetime(2026, 11, 13, 1, 0, tzinfo=timezone.utc)


def test_overnight_window_uses_the_prints_own_instant_at_the_close():
    """03:59:59 ET remains in the occurrence that began at 20:00 ET."""
    from zoneinfo import ZoneInfo

    print_instant = datetime(2026, 11, 13, 3, 59, 59, tzinfo=ZoneInfo(EASTERN))
    start = sessions.session_window_start(print_instant, OVERNIGHT)
    assert start == datetime(2026, 11, 13, 1, 0, tzinfo=timezone.utc)
    next_instant = print_instant.replace(second=0, minute=0, hour=4)
    assert sessions.session_window_start(next_instant, OVERNIGHT) is None


def test_a_naive_instant_is_read_as_utc():
    """The boundary rule does not silently assume local wall time."""
    naive = datetime(2026, 11, 12, 14, 30)  # 09:30 ET
    assert market_session(naive) == REGULAR


# ── live_print: the regular branch ───────────────────────────────────────────


def test_yahoo_regular_block_keeps_its_own_print_and_baseline():
    """The regular block remains distinct from a newer extended-session print."""
    premarket_change = (523.45 - 521.12) / 521.12 * 100
    live = live_print(
        "YAHOO",
        {
            "regular": {
                "price": 521.12,
                "change_vs_previous_close_pct": -2.257,
                "reference_close": 533.16,
                "as_of_utc": "2026-11-12T21:00:00+00:00",
            },
            "pre_market": {
                "price": 523.45,
                "change_vs_previous_close_pct": premarket_change,
                "reference_close": 521.12,
                "as_of_utc": "2026-11-13T09:00:00+00:00",
            },
        },
    )
    assert live["price"] == pytest.approx(523.45)
    assert live["session"] == PRE_MARKET
    assert live["field"] == "pre_market.price"
    assert live["reference_close"] == pytest.approx(521.12)
    assert live["change_percent"] == pytest.approx(premarket_change)
    implied = (live["price"] - live["reference_close"]) / live["reference_close"] * 100
    assert implied == pytest.approx(live["change_percent"], abs=1e-9)


# ── live_print: the extended branch ──────────────────────────────────────────


def test_premarket_print_replaces_the_stale_regular_close():
    """Yahoo's newest named block replaces its stale regular-session reading."""
    live = live_print(
        "YAHOO",
        {
            "price": 355.36,
            "change_pct": -0.0759,
            "previous_close": 348.51,
            "market_time": 1794493485,
            "pre_market": {
                "price": 357.9,
                "change_vs_previous_close_pct": 0.638,
                "reference_close": 355.36,
                "as_of_utc": "2026-11-13T09:00:00+00:00",
            },
        },
    )
    assert live["price"] == pytest.approx(357.9)
    assert live["session"] == PRE_MARKET
    assert live["field"] == "pre_market.price"
    assert live["timestamp"] == parse_market_timestamp("2026-11-13T09:00:00+00:00")
    # The extended print's own stated change, not one inferred from another block.
    assert live["reference_close"] == pytest.approx(355.36)
    assert live["change_percent"] == pytest.approx(0.638)


def test_postmarket_print_is_used_when_the_active_provider_names_it():
    live = live_print(
        "YAHOO",
        {
            "price": 355.36,
            "change_pct": -0.0759,
            "post_market": {
                "price": 354.1,
                "change_vs_previous_close_pct": -0.354,
                "reference_close": 355.36,
                "as_of_utc": "2026-11-13T01:00:00+00:00",
            },
        },
    )
    assert live["price"] == pytest.approx(354.1)
    assert live["session"] == POST_MARKET
    assert live["field"] == "post_market.price"
    assert live["reference_close"] == pytest.approx(355.36)
    assert live["change_percent"] == pytest.approx(-0.354)


def test_stockanalysis_regular_fallback_does_not_invent_an_extended_print():
    """A named session without its extended block keeps the regular reading."""
    live = live_print(
        "SA",
        {
            "price": 355.36,
            "change_percent": -0.0759,
            "previous_close": 348.51,
            # 21:00 UTC is 16:00 ET, so an undated extended price must not make
            # the fallback inherit that regular print's post-market timestamp.
            "price_timestamp": "2026-11-12T20:59:00+00:00",
            "has_extended_hours": False,
            "extended_hours": {"session": "Pre-market", "price": None},
        },
    )
    assert live["price"] == pytest.approx(355.36)
    assert live["session"] == REGULAR
    assert live["field"] == "price"
    assert live["reference_close"] == pytest.approx(348.51)


def test_investing_regular_fallback_keeps_price_and_print_time_together():
    live = live_print(
        "INVESTING",
        {
            "price": 355.36,
            "change_percent": -0.0759,
            "previous_close": 348.51,
            "price_timestamp": "2026-11-12T20:59:00+00:00",
            "extended_kind": "premarket",
            "extended_hours": {"price": None, "price_timestamp": None},
        },
    )
    assert live["price"] == pytest.approx(355.36)
    assert live["session"] == REGULAR
    assert live["field"] == "instrument.price.last"
    assert live["timestamp"] == parse_market_timestamp("2026-11-12T20:59:00+00:00")
    assert live["reference_close"] == pytest.approx(348.51)


def test_stockanalysis_extended_baseline_differs_from_regular_baseline():
    """An extended block measures against the regular close, not its own prior close."""
    payload = {
        "price": 521.12,
        "change_percent": -2.257,
        "previous_close": 533.16,
        "price_timestamp": "2026-11-12T21:00:00+00:00",
        "has_extended_hours": True,
        "extended_hours": {
            "price": 523.45,
            "session": "Pre-market",
            "previous_close": 521.12,
            "change_percent": 0.446,
            "price_timestamp": "2026-11-13T09:00:00+00:00",
        },
    }
    live = live_print("SA", payload)
    regular = live_print("SA", {**payload, "has_extended_hours": False})
    assert live["reference_close"] == pytest.approx(521.12)
    assert regular["reference_close"] == pytest.approx(533.16)
    assert live["reference_close"] != pytest.approx(regular["reference_close"])


# ── active provider print selection ──────────────────────────────────────────


def test_finviz_last_close_is_already_the_live_print():
    """Finviz needs no swap, and its baseline is the snapshot's Prev Close."""
    live = live_print(
        "FINVIZ",
        {
            "last_close": {
                "price": 158.9,
                "date": "Nov 12 • 8:01 AM ET",
                "change_percent": -8.54,
            },
            "snapshot_numeric": {"Prev Close": 173.73},
        },
    )
    assert live["price"] == pytest.approx(158.9)
    assert live["field"] == "last_close.price"
    assert live["reference_close"] == pytest.approx(173.73)
    # The rendered time is understood, and it lands in the pre-market window.
    assert live["session"] == PRE_MARKET


def test_yahoo_fullday_print_is_used_but_stays_undated():
    """``fulldayPrice`` has no print time, so it is never stamped with one."""
    live = live_print(
        "YAHOO",
        {
            "price": 355.63,
            "change_pct": 2.043,
            "previous_close": 348.51,
            "market_time": 1794430801,
            "fullday_price": 356.853,
            "fullday_change_percent": 0.42,
        },
    )
    assert live["price"] == pytest.approx(356.853)
    assert live["field"] == "fullday_price"
    assert live["timestamp"] is None
    assert live["reference_close"] == pytest.approx(355.63)
    assert live["change_percent"] == pytest.approx(0.42)


def test_yahoo_regular_quote_is_used_when_there_is_no_fullday_print():
    live = live_print(
        "YAHOO",
        {
            "price": 355.63,
            "change_pct": 2.043,
            "previous_close": 348.51,
            "market_time": 1794430801,
        },
    )
    assert live["price"] == pytest.approx(355.63)
    assert live["field"] == "price"
    assert live["timestamp"] == parse_market_timestamp(1794430801)


def test_stockanalysis_extended_block_is_the_live_print():
    live = live_print(
        "SA",
        {
            "price": 331.9,
            "change_percent": -1.9,
            "previous_close": 338.32,
            "price_timestamp": "2026-11-04T20:00:00+00:00",
            "has_extended_hours": True,
            "extended_hours": {
                "price": 329.8,
                "session": "Post-market",
                "previous_close": 331.9,
                "change_percent": -0.63,
                "price_timestamp": "2026-11-04T21:30:00+00:00",
            },
        },
    )
    assert live["price"] == pytest.approx(329.8)
    assert live["session"] == POST_MARKET
    assert live["field"] == "extended_hours.price"
    assert live["reference_close"] == pytest.approx(331.9)


def test_bloomberg_price_keeps_its_own_print_time():
    live = live_print(
        "BLOOMBERG",
        {
            "price": 332.1,
            "change_percent": -1.8,
            "previous_close": 338.32,
            # 15:27 UTC is 10:27 ET, inside the regular session.
            "print_time": "2026-11-04T15:27:00+00:00",
        },
    )
    assert live["price"] == pytest.approx(332.1)
    assert live["field"] == "price"
    assert live["session"] == REGULAR
    assert live["timestamp"] == parse_market_timestamp("2026-11-04T15:27:00+00:00")


def test_a_missing_price_is_reported_as_missing_not_zero():
    """No usable number means no price, never a fabricated zero."""
    live = live_print("BLOOMBERG", {"price": None, "previous_close": 338.32})
    assert live["price"] is None
    assert live["timestamp"] is None
    assert live["session"] is None


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_numbers_are_not_prices(value):
    assert sessions._number(value) is None
    live = live_print("BLOOMBERG", {"price": value, "previous_close": 338.32})
    assert live["price"] is None


def test_session_names_map_every_provider_spelling():
    """The exported vocabulary covers the labels the feeds actually send."""
    for raw, expected in (
        ("premarket", PRE_MARKET),
        ("pre", PRE_MARKET),
        ("pre_market", PRE_MARKET),
        ("market", REGULAR),
        ("regular", REGULAR),
        ("postmarket", POST_MARKET),
        ("post", POST_MARKET),
        ("post_market", POST_MARKET),
        ("out_of_session", OVERNIGHT),
        ("overnight", OVERNIGHT),
    ):
        assert sessions.SESSION_NAMES[raw] == expected
