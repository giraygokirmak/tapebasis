"""Tests for the reconciliation engine (no network)."""
from __future__ import annotations

import pytest

from tapebasis.providers_state import (
    DataProvider,
    Verification,
    envelope,
    provider_from_answered,
)
from tapebasis.reconcile import (
    BLOOMBERG,
    DEFAULT_ORDER,
    FINVIZ,
    INVESTING,
    SA,
    TRADINGVIEW,
    YAHOO,
    Attempt,
    FieldSpec,
    Pair,
    ask,
    compare_numeric,
    compare_symbol,
    compare_values,
    field_source,
    finalize,
    merge_many,
    single,
)


def _ok(provider, value):
    return Attempt(provider, True, value=value)


def _fail(provider, message="boom"):
    return Attempt(
        provider,
        False,
        error={"provider": provider, "code": "PROVIDER_ERROR", "message": message},
    )


# ── provider state ──────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "answered,expected",
    [
        ((), DataProvider.NONE),
        (("FINVIZ",), DataProvider.FINVIZ),
        (("YAHOO",), DataProvider.YAHOO),
        (("FINVIZ", "YAHOO"), DataProvider.ALL),
        (("FINVIZ", "YAHOO", "SA"), DataProvider.ALL),
        (("FINVIZ", "YAHOO", "INVESTING"), DataProvider.ALL),
        (("FINVIZ", "SA", "BLOOMBERG"), DataProvider.ALL),
    ],
)
def test_provider_from_answered(answered, expected):
    assert provider_from_answered(answered) is expected


def test_all_means_coverage_not_agreement():
    """A subset answering is still ALL; it says nothing about agreement."""
    assert provider_from_answered(["FINVIZ", "YAHOO"]) is DataProvider.ALL
    assert provider_from_answered(["FINVIZ"]) is DataProvider.FINVIZ


def test_envelope_notice_is_explicit_for_single_source():
    body = envelope({"price": 1}, provider=DataProvider.YAHOO)
    assert body["data_provider"] == YAHOO
    assert body["verification"] == Verification.SINGLE_SOURCE.value
    assert "single-source" in body["notice"].lower()


def test_retired_enum_remains_a_compatibility_label():
    """Retired enum compatibility never represents active provider coverage."""
    assert DataProvider.TRADINGVIEW.value == TRADINGVIEW
    assert provider_from_answered((TRADINGVIEW,)) is DataProvider.TRADINGVIEW
    body = envelope(None, provider=DataProvider.NONE)
    assert body["providers_answered"] == []
    assert TRADINGVIEW not in body["providers_answered"]


def test_partial_requires_multiple_answers_and_a_failed_asked_leg():
    """A single surviving answer remains single-source, not PARTIAL."""
    assert provider_from_answered(
        [FINVIZ, YAHOO, SA], [FINVIZ, YAHOO, SA, INVESTING]
    ) is DataProvider.PARTIAL
    assert provider_from_answered([YAHOO], [FINVIZ, YAHOO]) is DataProvider.YAHOO


def test_envelope_all_does_not_claim_verification():
    body = envelope({"price": 1}, provider=DataProvider.ALL, providers_answered=["FINVIZ", "YAHOO"])
    assert body["verification"] == Verification.MULTI_SOURCE.value
    assert "agreement is a separate axis" in body["notice"].lower()
    assert body["providers_answered"] == ["FINVIZ", "YAHOO"]


def test_envelope_none_says_do_not_present():
    body = envelope(None, provider=DataProvider.NONE)
    assert body["verification"] == Verification.UNAVAILABLE.value
    assert "Do not present" in body["notice"]


# ── comparison ──────────────────────────────────────────────────────────────


def test_compare_numeric_within_tolerance():
    row = compare_numeric(331.90, 331.89, tolerance_pct=0.5)
    assert row["match"] is True
    assert row["diff_pct"] < 0.5


def test_compare_numeric_outside_tolerance():
    row = compare_numeric(100.0, 110.0, tolerance_pct=0.5)
    assert row["match"] is False


def test_compare_numeric_coerces_annotated_strings():
    # Finviz cells like "351.73 -5.64%" must still parse.
    row = compare_numeric(351.73, "351.73 -5.64%", tolerance_pct=0.5)
    assert row["fv"] == "351.73 -5.64%"
    assert row["match"] is True


def test_compare_numeric_non_numeric_is_unknown():
    row = compare_numeric("n/a", 1.0)
    assert row["match"] is None


def test_compare_numeric_absolute_floor_protects_small_values():
    # A 0.01 vs 0.02 difference is 50% relative but trivial in absolute terms.
    strict = compare_numeric(0.01, 0.02, tolerance_pct=5.0)
    floored = compare_numeric(0.01, 0.02, tolerance_pct=5.0, absolute_floor=0.5)
    assert strict["match"] is False
    assert floored["match"] is True


def test_compare_symbol_normalises_case():
    assert compare_symbol("NASDAQ:AAPL", "aapl")["match"] is False
    assert compare_symbol("AAPL", "aapl")["match"] is True


def test_compare_values_rejects_blank_symbols_instead_of_calling_them_equal():
    row = compare_values({YAHOO: "", FINVIZ: "   "}, kind="symbol")

    assert row["match"] is None
    assert row["not_comparable"] is True
    assert row["pairs"][0]["match"] is None
    assert "no usable symbol" in row["pairs"][0]["not_comparable"]


def test_compare_values_is_pairwise_across_three_providers():
    row = compare_values(
        {SA: 100.0, FINVIZ: 100.1, YAHOO: 100.2}, tolerance_pct=0.5
    )
    assert row["match"] is True
    assert {tuple(p["between"]) for p in row["pairs"]} == {
        (FINVIZ, SA),
        (YAHOO, SA),
        (FINVIZ, YAHOO),
    }
    assert row["values"] == {SA: 100.0, FINVIZ: 100.1, YAHOO: 100.2}


def test_compare_values_flags_any_disagreeing_pair():
    row = compare_values({SA: 100.0, FINVIZ: 100.1, YAHOO: 150.0})
    assert row["match"] is False
    disagreeing = [p for p in row["pairs"] if p["match"] is False]
    assert len(disagreeing) == 2  # YAHOO against each of the other two


def test_compare_values_single_reading_is_unknown():
    row = compare_values({SA: 100.0, FINVIZ: None})
    assert row["match"] is None
    assert row["values"] == {SA: 100.0}


def test_compare_values_keeps_non_numeric_pairs_visible_and_not_comparable():
    row = compare_values({SA: "n/a", FINVIZ: "pending"})
    assert row["match"] is None
    assert row["not_comparable"] is True
    assert row["values"] == {SA: "n/a", FINVIZ: "pending"}
    assert len(row["pairs"]) == 1
    assert row["pairs"][0]["match"] is None
    assert "non-numeric" in row["pairs"][0]["not_comparable"]


def test_notice_does_not_claim_agreement_without_a_comparable_pair():
    specs = (FieldSpec("status", fv_get=lambda p: p["status"], yh_get=lambda p: p["status"]),)
    merged = merge_many(
        {YAHOO: {"status": "n/a"}, FINVIZ: {"status": "pending"}},
        specs,
    )
    from tapebasis.reconcile import notice_for

    notice = notice_for(merged)
    assert "Compared fields agree within tolerance" not in notice
    assert "status" in merged.not_comparable
    assert merged.mismatches == []
    assert "status" in notice
    assert "No compared fields reached an agreement verdict." in notice


def test_session_reason_takes_precedence_over_generic_missing_time():
    row = compare_values(
        {SA: 100, FINVIZ: 100},
        sessions={SA: "post_market", FINVIZ: None},
        require_all_times=True,
        max_skew_seconds=15 * 60,
        session_boundary=True,
    )

    reason = row["pairs"][0]["not_comparable"]
    assert row["match"] is None
    assert "different trading sessions" in reason
    assert "post_market" in reason and "None" in reason
    assert "at least one provider reported no print time" not in reason

def test_undated_pair_does_not_block_the_other_dated_pair():
    """One missing print time invalidates only the pairs that contain it."""
    row = compare_values(
        {FINVIZ: 169.92, YAHOO: 169.9275, SA: 169.9225},
        times={
            FINVIZ: None,
            YAHOO: "2026-11-13T10:08:00Z",
            SA: "2026-11-13T10:08:11.123+00:00",
        },
        sessions={
            FINVIZ: "pre_market",
            YAHOO: "pre_market",
            SA: "pre_market",
        },
        require_all_times=True,
        max_skew_seconds=900,
        session_boundary=True,
    )

    assert row["match"] is True
    assert row["diff_pct"] == pytest.approx(0.0029)
    assert len(row["pairs"]) == 3
    for pair in row["pairs"]:
        if FINVIZ in pair["between"]:
            assert pair["match"] is None
            assert "undated" in pair["not_comparable"]
        else:
            assert pair["match"] is True
            assert "not_comparable" not in pair


# ── merge ───────────────────────────────────────────────────────────────────


def test_merge_reports_agreement_and_mismatch():
    specs = (
        FieldSpec(
            "price", fv_get=lambda p: p["price"], yh_get=lambda p: p["price"]
        ),
        FieldSpec(
            "rsi", fv_get=lambda p: p["rsi"], sa_get=lambda p: p["rsi"]
        ),
    )
    merged = merge_many(
        {
            YAHOO: {"price": 10.0},
            FINVIZ: {"price": 10.05, "rsi": 70.0},
            SA: {"rsi": 50.0},
        },
        specs,
    )
    assert merged.provider is DataProvider.ALL
    assert merged.mismatches == ["rsi"]
    # No timestamps on either side, so the documented Finviz default applies.
    assert merged.data["price"] == 10.05
    assert {c["field"]: c["match"] for c in merged.comparisons} == {
        "price": True,
        "rsi": False,
    }


def test_field_source_names_one_provider_and_orders_the_rest():
    """``field_source`` never collapses coverage into the source label.

    ``source`` is the one provider whose reading went into ``data``;
    ``supplied`` is every provider that returned a reading, in display order
    even when passed out of order; ``compared`` is narrower when pairs could not
    be judged; ``agreement`` survives unchanged so the caller cannot tell a
    cross-check (True/False) from a single reading (None).
    """
    descriptor = field_source(
        YAHOO, [YAHOO, SA, FINVIZ], False
    )
    assert descriptor == {
        "source": YAHOO,
        "supplied": [FINVIZ, YAHOO, SA],
        "compared": [FINVIZ, YAHOO, SA],
        "agreement": False,
    }


def test_field_source_separates_who_answered_from_who_was_judged():
    """``supplied`` and ``compared`` answer different questions.

    Five providers can have a price while only some pairs were comparable.
    Reading ``agreement: true`` as "every provider agreed" is exactly the
    mistake the split exists to stop, so ``compared`` must not be filled from
    the supplied set.
    """
    from tapebasis.reconcile import SA

    descriptor = field_source(
        SA,
        [FINVIZ, YAHOO],
        True,
        supplied=[FINVIZ, YAHOO, SA],
    )
    assert descriptor["supplied"] == [FINVIZ, YAHOO, SA]
    assert descriptor["compared"] == [FINVIZ, YAHOO]
    assert descriptor["agreement"] is True


def test_field_source_leaves_compared_empty_when_nothing_was_judged():
    """A single reading was never cross-checked, so it claims no comparison."""
    descriptor = field_source(FINVIZ, (), None, supplied=[FINVIZ])
    assert descriptor == {
        "source": FINVIZ,
        "supplied": [FINVIZ],
        "compared": [],
        "agreement": None,
    }


def test_field_source_never_treats_none_as_an_answering_provider():
    """NONE denotes no observation, including through a legacy supplied list."""
    descriptor = field_source("NONE", ["NONE"], None, supplied=["NONE"])
    assert descriptor == {
        "source": "NONE", "supplied": [], "compared": [], "agreement": None,
    }


def test_compared_providers_excludes_pairs_that_reached_no_verdict():
    """Only providers on a side of a judged pair are counted as compared."""
    from tapebasis.reconcile import compare_values, compared_providers

    row = compare_values(
        {SA: 10.0, FINVIZ: 10.0, YAHOO: 10.0},
        times={
            SA: "2026-11-03T20:00:00+00:00",
            FINVIZ: "2026-11-03T20:00:00+00:00",
            YAHOO: "2026-11-04T20:00:00+00:00",
        },
        session_boundary=True,
    )
    assert row["match"] is True
    # Yahoo sits a session away from the other two, so its pairs were not
    # judged: it supplied a reading but corroborated nothing.
    assert compared_providers(row) == [FINVIZ, SA]
    assert compared_providers(None) == []


def test_field_source_keeps_an_unknown_source_visible():
    """A source outside PROVIDER_ORDER is still listed, not dropped."""
    descriptor = field_source("MY_FEED", [], None)
    assert descriptor == {
        "source": "MY_FEED",
        "supplied": ["MY_FEED"],
        "compared": [],
        "agreement": None,
    }


def test_field_of_a_compared_reading_still_names_one_source():
    """A cross-checked field never reads as a joint product of every provider.

    Four providers supply a price that agrees within tolerance; the value is
    still Finviz's print (it is freshest), so ``source`` is FINVIZ alone while
    ``compared`` names all four and ``agreement`` records the cross-check. The
    old ``"ALL"`` label hid the first fact behind the second.
    """
    from tapebasis.reconcile import SA

    specs = (
        FieldSpec(
            "price",
            fv_get=lambda p: p["price"],
            yh_get=lambda p: p["price"],
            sa_get=lambda p: p["price"],
            bb_get=lambda p: p["price"],
        ),
    )
    merged = merge_many(
        {
            BLOOMBERG: {"price": 10.0},
            FINVIZ: {"price": 10.0},
            YAHOO: {"price": 10.0},
            SA: {"price": 10.0},
        },
        specs,
        times={
            BLOOMBERG: "2026-11-03T20:00:00+00:00",
            FINVIZ: "2026-11-03T21:00:00+00:00",
            YAHOO: "2026-11-03T20:00:00+00:00",
            SA: "2026-11-03T20:00:00+00:00",
        },
    )
    assert merged.fields["price"] == {
        "source": FINVIZ,
        "supplied": [FINVIZ, YAHOO, SA, BLOOMBERG],
        "compared": [FINVIZ, YAHOO, SA, BLOOMBERG],
        "agreement": True,
    }
    # The envelope serialises the descriptor verbatim: no ALL anywhere.
    body = finalize(
        Pair(attempts={}),
        specs=specs,
    )
    assert all(
        set(entry) == {"source", "supplied", "compared", "agreement"}
        for entry in body["fields"].values()
    )


def test_not_comparable_field_reports_null_agreement_not_a_consent():
    """A field judged not comparable keeps its readings but claims no agreement.

    ``agreement: None`` is the honest value: the readings exist, they were simply
    not judged, so the response cannot present them as corroborating each other
    either way.
    """
    from tapebasis.reconcile import compare_values

    row = compare_values(
        {SA: 1.1, FINVIZ: 1.1},
        not_comparable_reason="no shared definition",
    )
    assert row["match"] is None
    assert row.get("not_comparable") is True


def test_merge_three_providers_resolves_to_freshest_print():
    specs = (
        FieldSpec(
            "price",
            fv_get=lambda p: p["price"],
            yh_get=lambda p: p["price"],
            sa_get=lambda p: p["price"],
        ),
    )
    merged = merge_many(
        {
            SA: {"price": 10.0},
            FINVIZ: {"price": 10.1},
            YAHOO: {"price": 10.2},
        },
        specs,
        times={
            SA: "2026-11-03T20:00:00+00:00",
            FINVIZ: "2026-11-03T20:30:00+00:00",
            YAHOO: "2026-11-03T21:00:00+00:00",
        },
    )
    assert merged.provider is DataProvider.ALL
    assert merged.chosen == YAHOO
    assert merged.data["price"] == 10.2
    # The value is Yahoo's print alone. ``source`` says so; ``compared`` carries
    # the coverage a blanket ALL used to hide, and ``agreement`` the cross-check
    # result. The three prices differ by more than the default tolerance, so
    # the field is a reported disagreement, not a joint product.
    assert merged.fields["price"] == {
        "source": YAHOO,
        "supplied": [FINVIZ, YAHOO, SA],
        "compared": [FINVIZ, YAHOO, SA],
        "agreement": False,
    }


def test_default_order_is_documented_and_stable():
    # Bloomberg is last: a delayed page must never outrank a live feed on a tie.
    # StockAnalysis sits just before it: a live feed, but the narrowest cover.
    assert DEFAULT_ORDER == (
        FINVIZ, TRADINGVIEW, YAHOO, "SA", "INVESTING", "BLOOMBERG"
    )
    merged = merge_many(
        {
            FINVIZ: {"price": 10.1},
            INVESTING: {"price": 10.0},
            YAHOO: {"price": 10.2},
        },
        (
            FieldSpec(
                "price",
                fv_get=lambda p: p["price"],
                yh_get=lambda p: p["price"],
                investing_get=lambda p: p["price"],
            ),
        ),
    )
    assert merged.chosen == FINVIZ
    assert merged.data["price"] == 10.1


def test_merge_falls_back_to_single_provider():
    merged = merge_many({YAHOO: {"price": 10.0}}, ())
    assert merged.provider is DataProvider.YAHOO
    assert merged.data == {"price": 10.0}
    assert merged.fields["price"] == {
        "source": YAHOO,
        "supplied": [YAHOO],
        "compared": [],
        "agreement": None,
    }


def test_merge_none_when_all_empty():
    merged = merge_many({YAHOO: None, FINVIZ: None}, ())
    assert merged.provider is DataProvider.NONE


def test_merge_keeps_fields_only_one_provider_offers():
    """Independent extra fields retain their active provider provenance."""
    merged = merge_many(
        {
            YAHOO: {"price": 10.0, "yahoo_only": "x"},
            FINVIZ: {"price": 10.0, "finviz_only": "y"},
        },
        (
            FieldSpec(
                "price", fv_get=lambda p: p["price"], yh_get=lambda p: p["price"]
            ),
        ),
        shapes={
            YAHOO: lambda p: {"yahoo_only": p["yahoo_only"]},
            FINVIZ: lambda p: {"finviz_only": p["finviz_only"]},
        },
    )
    assert merged.data["yahoo_only"] == "x"
    assert merged.data["finviz_only"] == "y"
    assert merged.fields["yahoo_only"] == {
        "source": YAHOO,
        "supplied": [YAHOO],
        "compared": [],
        "agreement": None,
    }
    assert merged.fields["finviz_only"] == {
        "source": FINVIZ,
        "supplied": [FINVIZ],
        "compared": [],
        "agreement": None,
    }


def test_merge_carries_yahoo_only_fields():
    merged = merge_many(
        {
            SA: {"price": 10.0},
            FINVIZ: {"price": 10.0},
            YAHOO: {"price": 10.0, "yh_only": "z"},
        },
        (
            FieldSpec(
                "price",
                fv_get=lambda p: p["price"],
                yh_get=lambda p: p["price"],
                sa_get=lambda p: p["price"],
            ),
        ),
        shapes={YAHOO: lambda p: {"yh_only": p["yh_only"]}},
    )
    assert merged.data["yh_only"] == "z"
    assert merged.fields["yh_only"] == {
        "source": YAHOO,
        "supplied": [YAHOO],
        "compared": [],
        "agreement": None,
    }


def test_uncontested_field_comes_from_the_freshest_provider():
    """``setdefault`` makes the first writer win, so the order has to be newest first.

    This iterated ``reversed(order)`` while claiming the opposite, which let the
    stalest provider fill every field the spec list did not compare. Regression
    coverage must keep a stale sector from replacing a fresh Finviz in live code.
    """
    merged = merge_many(
        {
            SA: {"price": 10.0, "sector": "stale-sector"},
            FINVIZ: {"price": 10.0, "sector": "fresh-sector"},
        },
        (FieldSpec("price", fv_get=lambda p: p["price"], sa_get=lambda p: p["price"]),),
        shapes={
            SA: lambda p: {"sector": p["sector"]},
            FINVIZ: lambda p: {"sector": p["sector"]},
        },
        times={
            SA: "2026-11-03T20:00:00+00:00",
            FINVIZ: "2026-11-03T21:00:00+00:00",
        },
    )
    assert merged.chosen == FINVIZ
    assert merged.data["sector"] == "fresh-sector"
    assert merged.fields["sector"] == {
        "source": FINVIZ,
        "supplied": [FINVIZ],
        "compared": [],
        "agreement": None,
    }


def test_uncontested_field_falls_back_to_the_documented_order_on_a_tie():
    """With no print-time difference, DEFAULT_ORDER decides, not iteration order."""
    merged = merge_many(
        {SA: {"price": 10.0, "sector": "sa"}, FINVIZ: {"price": 10.0, "sector": "fv"}},
        (FieldSpec("price", fv_get=lambda p: p["price"], sa_get=lambda p: p["price"]),),
        shapes={
            SA: lambda p: {"sector": p["sector"]},
            FINVIZ: lambda p: {"sector": p["sector"]},
        },
    )
    assert merged.chosen == FINVIZ
    assert merged.data["sector"] == "fv"


# ── pair semantics ──────────────────────────────────────────────────────────


def test_single_active_provider_marks_others_not_attempted():
    pair = single(YAHOO, {"price": 331.9, "previous_close": 338.32})
    assert pair.provider is DataProvider.YAHOO
    assert pair.answered == [YAHOO]
    assert pair.payload(YAHOO)["price"] == 331.9
    assert pair.errors == []
    assert pair.tv.error["code"] == "NOT_ATTEMPTED"
    assert pair.fv.error["code"] == "NOT_ATTEMPTED"


@pytest.mark.asyncio
async def test_disabled_tradingview_is_outside_call_scope():
    """Only the retired callback does not run or enter requested scope."""
    calls = 0

    async def retired_call():
        """Fail rather than permit a disabled adapter invocation."""
        nonlocal calls
        calls += 1
        raise AssertionError("disabled TradingView callback was invoked")

    pair = await ask(retired_call)
    assert calls == 0
    assert pair.asked == []
    assert pair.answered == []
    assert pair.provider is DataProvider.NONE
    assert pair.errors == []
    assert pair.tv.provider == TRADINGVIEW
    assert not pair.tv.ok
    assert pair.tv.error == {
        "provider": TRADINGVIEW,
        "code": "NOT_ATTEMPTED",
        "message": "TRADINGVIEW has no endpoint for this request",
    }


@pytest.mark.asyncio
async def test_active_ask_runs_every_leg_and_survives_one_failure():
    """One active failure is visible, while all other active legs still answer."""

    async def finviz_quote():
        raise RuntimeError("nope")

    async def yahoo_quote():
        return {"price": 331.9}

    async def stockanalysis_quote():
        return {"price": 331.91}

    pair = await ask(
        None,
        finviz_quote,
        yahoo_quote,
        sa_fn=stockanalysis_quote,
    )
    assert not pair.fv.ok and pair.yh.ok and pair.sa.ok
    assert pair.asked == [FINVIZ, YAHOO, SA]
    assert pair.answered == [YAHOO, SA]
    assert pair.provider is DataProvider.PARTIAL
    assert [error["provider"] for error in pair.errors] == [FINVIZ]
    assert TRADINGVIEW not in pair.asked


@pytest.mark.asyncio
async def test_ask_with_missing_active_provider_is_not_an_error():
    async def yahoo_quote():
        return {"price": 331.9}

    pair = await ask(fv_fn=yahoo_quote, yahoo_fn=None)
    assert pair.provider is DataProvider.FINVIZ
    assert pair.asked == [FINVIZ]
    assert pair.answered == [FINVIZ]
    assert pair.errors == []
    assert pair.yh.error["code"] == "NOT_ATTEMPTED"


@pytest.mark.asyncio
async def test_ask_reports_not_applicable_without_an_error():
    from tapebasis.providers_state import NotApplicable

    async def yahoo_quote():
        return {"price": 331.9}

    async def not_carried():
        raise NotApplicable(FINVIZ, "Finviz does not carry spot gold")

    pair = await ask(fv_fn=not_carried, yahoo_fn=yahoo_quote)
    assert pair.fv.error["code"] == "NOT_ATTEMPTED"
    assert pair.asked == [YAHOO]
    assert pair.answered == [YAHOO]
    assert pair.provider is DataProvider.YAHOO
    assert pair.errors == []


def test_finalize_override_data_and_provider():
    pair = Pair(
        attempts={
            SA: _ok(SA, {"a": 1}),
            FINVIZ: _ok(FINVIZ, {"a": 1}),
        }
    )
    body = finalize(pair, data={"custom": True}, provider=DataProvider.ALL)
    assert body["data"] == {"custom": True}
    assert body["data_provider"] == "ALL"


def test_additional_errors_preserve_primary_failures_and_extra_contract():
    """Secondary failures append without changing existing extra error behavior."""
    pair = Pair(attempts={
        SA: _ok(SA, {"a": 1}),
        FINVIZ: _fail(FINVIZ, "primary failure"),
    })
    replacement = [{
        "provider": FINVIZ, "code": "NO_DATA", "message": "row-scoped",
    }]
    legacy = finalize(pair, extra={"errors": replacement}, data={"a": 1})
    assert legacy["errors"] == replacement

    extra_failure = {
        "provider": YAHOO,
        "code": "UPSTREAM_TIMEOUT",
        "message": "overnight timed out",
        "detail": {"capability": "overnight"},
    }
    combined = finalize(
        pair,
        additional_errors=[extra_failure],
        data={"a": 1},
    )
    assert combined["errors"] == [*pair.errors, extra_failure]
