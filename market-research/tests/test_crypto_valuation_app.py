import json

from market_research.research.crypto.scenario_io import dump_scenario
from market_research.research.crypto.valuation import Allocation, Scenario
from streamlit.testing.v1 import AppTest


def valuation_app(example=True, price=None, as_of="2026-12-13T00:00:00Z"):
    return AppTest.from_string(
        f"""
import streamlit as st
import pandas as pd
from market_research.app_crypto_valuation import render_valuation

st.session_state.setdefault("crypto_example", {example})
render_valuation({price}, pd.Series(dtype=float),as_of=pd.Timestamp("{as_of}"))
""",
        default_timeout=15,
    ).run()


def test_empty_example_and_reset():
    app = valuation_app()
    assert not app.exception
    assert any(w.label == "計算例の現在評価（USD）" and w.value == "57,953" for w in app.metric)
    assert any(w.value == "16.46%" for w in app.metric)
    assert any("完全希薄化" in w.value and "7.16%" in w.value for w in app.caption)
    app.number_input(key="btc_gold_usd").set_value(8.5).run()
    assert not app.exception
    assert any(w.value == "35,186" for w in app.metric)
    assert any(w.value == "27.11%" for w in app.metric)
    assert any("完全希薄化" in w.value and "11.78%" in w.value for w in app.caption)
    app.number_input(key="btc_supply").set_value(2000.0).run()
    assert not any("完全希薄化" in w.value for w in app.caption)
    app.button(key="btc_reset").click().run()
    assert app.number_input(key="btc_gold_usd").proto.set_value
    assert app.number_input(key="btc_gold_usd").proto.value == 14
    assert app.number_input(key="btc_supply").proto.value == 2100
    assert any(w.value == "57,953" for w in app.metric)
    app.button(key="btc_exit_example").click().run()
    assert not app.exception
    assert not any("計算例の現在評価" in w.label for w in app.metric)


def test_real_price_is_distinct_and_infeasible_condition_has_reason():
    app = valuation_app(False, 190000)
    assert not app.exception
    assert any(w.value == "190,000" for w in app.metric)
    assert not any("計算例" in w.label for w in app.metric)
    assert any("0〜100%" in w.value for w in app.caption)
    assert any("格子" in w.value for w in app.caption)


def test_early_cutoff_does_not_claim_access_to_gold_report():
    app = valuation_app(False, 20000, "2026-11-04T04:59:59Z")
    assert not app.exception
    assert all("gold.org" not in w.value for w in app.caption)
    released = valuation_app(False, 20000, "2026-11-04T05:00:00Z")
    assert any("gold.org" in w.value for w in released.caption)


def test_zero_probability_shows_reason_and_keeps_value():
    app = valuation_app()
    app.number_input(key="btc_probability").set_value(0.0).run()
    assert not app.exception
    assert any(w.value == "0" and "現在評価" in w.label for w in app.metric)
    assert any("定着確率が0%" in w.value for w in app.caption)


def test_uploaded_controls_and_invalid_import_recovery():
    app = valuation_app(False, 47700)
    raw = dump_scenario(
        Scenario(8.5e12, 0.20, 0.70, 0.0, 21e6, 5, 0.1),
        (Allocation("年金", 100e12, 0.5, 0.05),),
    )
    app.get("file_uploader")[0].upload("inputs.json", raw, "application/json").run()
    assert not app.exception
    assert app.number_input(key="btc_gold_usd").value == 8.5
    assert app.number_input(key="btc_gold_usd").proto.set_value
    assert app.number_input(key="btc_gold_usd").proto.value == 8.5
    assert any(w.label == "年金の必要配分率" and w.value == "4.61%" for w in app.metric)
    app.get("file_uploader")[0].clear().run()
    app.get("file_uploader")[0].upload("bad.json", b"{}", "application/json").run()
    assert not app.exception
    assert app.warning
    assert app.number_input(key="btc_gold_usd").value == 8.5
    app.button(key="btc_reset").click().run()
    assert not app.warning
    assert app.number_input(key="btc_gold_usd").value == 14


def test_example_can_compare_another_price_without_mutating_saved_price():
    app = valuation_app(True, 190000)
    app.number_input(key="btc_example_price").set_value(20000.0).run()
    assert any(w.label == "計算例の価格（USD）" and w.value == "20,000" for w in app.metric)
    app.button(key="btc_exit_example").click().run()
    assert any(w.label == "BTC終値（USD）" and w.value == "190,000" for w in app.metric)


def test_owner_editor_keeps_two_edits_and_survives_navigation():
    app = valuation_app()
    editor = app.dataframe[0].proto.id
    edits = {}
    for column, value in (("資産（兆USD）", 100), ("採用率（%）", 50)):
        # AppTest has no public editor API. Submit the browser's cumulative edit set.
        edits[column] = value
        state = app._tree.get_widget_states()
        state.widgets.add(
            id=editor,
            string_value=json.dumps(
                {"edited_rows": {0: edits}, "deleted_rows": [], "added_rows": []}
            ),
        )
        app._run(state)
        assert not app.exception
        assert app.dataframe[0].proto.id == editor
    assert app.session_state["btc_rows"][0] == Allocation("個人", 100e12, 0.5, 0)
    app.button(key="btc_exit_example").click().run()
    app.button(key="btc_enter_example").click().run()
    assert app.dataframe[0].value.iloc[0].tolist() == ["個人", 100, 50, 0]
    app.button(key="btc_reset").click().run()
    assert app.dataframe[0].value.iloc[0].tolist() == ["個人", 0, 0, 0]
