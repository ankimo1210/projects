"""Interactive BTC holding-demand scenarios for the saved-data workspace."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time, timedelta

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .alfred import NY
from .research.crypto.overview import implied_history
from .research.crypto.scenario_io import dump_scenario, load_scenario
from .research.crypto.valuation import (
    Allocation,
    Scenario,
    Valuation,
    allocation_total,
    evaluate,
    required_weight,
    settlement_balance,
)

_DEFAULT = Scenario(14e12, 0.20, 0.70, 0.0, 21e6, 5, 0.1)
_GOLD_AVAILABLE = datetime.combine(date(2026, 11, 3) + timedelta(days=1), time.min, NY)
_EMPTY_ROWS = tuple(
    Allocation(name, 0.0, 0.0, 0.0) for name in ("個人", "年金", "保険", "事業会社", "公的部門")
)
_FIELDS = {
    "gold_usd": ("将来の金評価額（兆USD）", 1e12, 0.5),
    "share": ("定着時の金対比（%）", 0.01, 1.0),
    "probability": ("定着確率（%）", 0.01, 5.0),
    "failure_usd": ("非定着時総額（兆USD）", 1e12, 0.1),
    "supply": ("将来供給（万BTC）", 1e4, 1.0),
    "years": ("評価まで（年）", 1, 1),
    "discount": ("年割引率（%）", 0.01, 1.0),
}


def current_scenario() -> Scenario:
    """Keep the applied assumptions available when widget keys expire on navigation."""
    return st.session_state.get("btc_scenario", _DEFAULT)


def _apply(s: Scenario, rows: tuple[Allocation, ...]) -> None:
    st.session_state.btc_scenario = s
    # Send actual widget updates. Changing only defaults leaves the browser's old values.
    for name, (_, unit, _) in _FIELDS.items():
        st.session_state[f"btc_{name}"] = s.years if name == "years" else getattr(s, name) / unit
    st.session_state.btc_rows = rows
    st.session_state.btc_owner = rows[0].name
    st.session_state.btc_editor_version = st.session_state.get("btc_editor_version", 0) + 1


def _reset() -> None:
    _apply(_DEFAULT, _EMPTY_ROWS)
    st.session_state.update(btc_example_price=47700.0, btc_flow=1.0, btc_days=1.0)
    st.session_state.pop("btc_import_error", None)
    st.session_state.btc_upload_version = st.session_state.get("btc_upload_version", 0) + 1


def _import(key: str) -> None:
    st.session_state.pop("btc_import_error", None)
    file = st.session_state[key]
    if file is not None:
        try:
            s, rows = load_scenario(file.getvalue())
            if s.years > 2**53 - 1:
                raise ValueError("年数が入力可能な範囲を超えています。")
            _apply(s, rows)
        except ValueError as exc:
            st.session_state.btc_import_error = str(exc)


def _edit_scenario() -> Scenario:
    original = current_scenario()
    values = {}
    for names in (
        ("gold_usd", "share", "probability"),
        ("failure_usd", "supply", "years", "discount"),
    ):
        for col, name in zip(st.columns(len(names)), names, strict=True):
            label, unit, step = _FIELDS[name]
            previous = getattr(original, name)
            initial = previous if name == "years" else previous / unit
            key = f"btc_{name}"
            st.session_state.setdefault(key, initial)
            entry = col.number_input(label, step=step, key=key)
            values[name] = previous if entry == initial else entry * unit
    scenario = Scenario(**values)
    evaluate(1.0, scenario)
    st.session_state.btc_scenario = scenario
    return scenario


def _metrics(price: float, s: Scenario, v: Valuation, *, example: bool) -> None:
    c1, c2, c3 = st.columns(3)
    c1.metric("計算例の価格（USD）" if example else "BTC終値（USD）", f"{price:,.0f}")
    c2.metric("計算例の現在評価（USD）" if example else "シナリオ評価（USD）", f"{v.value:,.0f}")
    c3.metric(
        "必要な定着時総額（兆USD）",
        "—" if v.required_total is None else f"{v.required_total / 1e12:,.3f}",
    )
    basis = "完全希薄化" if s.supply == 21e6 else "想定供給枚数"
    mark = price * s.supply
    st.caption(
        f"比較価格 × {s.supply / 1e4:,.1f}万BTC（{basis}ベース）＝ {mark / 1e12:,.3f}兆USD。"
        f"入力した金評価額の{mark / s.gold_usd:.2%}に相当します。"
    )
    st.caption(
        f"{s.years}年後の評価総額を確率加重し、年率{s.discount:.2%}で割り引いた試算。途中の保有便益は含みません。"
    )
    st.markdown("**同じ価格になる条件**")
    for col, label, implied, assumed in zip(
        st.columns(3),
        ("必要金比率", "必要定着確率", "必要年割引率"),
        (v.required_share, v.required_probability, v.required_discount),
        (s.share, s.probability, s.discount),
        strict=True,
    ):
        col.metric(label, "—" if implied is None else f"{implied:.2%}")
        col.caption(f"入力値 {assumed:.2%}")
    for reason in dict.fromkeys(v.reasons.values()):
        st.caption(reason)
    st.caption(
        "各列はほかの条件を固定して1つずつ逆算しています。失敗リスクを確率と割引率に二重に見込まないよう注意してください。"
    )


def _heatmap(price: float, s: Scenario) -> None:
    shares = [5, 10, 15, 20, 30]
    probs = [30, 50, 70, 90]
    grid = np.array(
        [
            [evaluate(price, replace(s, share=x / 100, probability=y / 100)).value for x in shares]
            for y in probs
        ]
    )
    fig = go.Figure(
        go.Heatmap(
            x=shares,
            y=probs,
            z=grid,
            colorscale=[[0, "#DFEDF9"], [0.5, "#F3F5F6"], [1, "#B1E2D0"]],
            zmin=0,
            zmax=2 * price,
            showscale=False,
            xgap=2,
            ygap=2,
            hovertemplate="金対比 %{x}%・確率 %{y}%<br>%{z:,.2f} USD<extra></extra>",
        )
    )
    # Solve the equality curve directly, including intersections between grid rows.
    if grid.min() <= price <= grid.max():
        levels = np.linspace(30, 90, 301)
        curve = [
            evaluate(price, replace(s, probability=float(y) / 100)).required_share for y in levels
        ]
        fig.add_scatter(
            x=[x * 100 if x is not None else None for x in curve],
            y=levels,
            mode="lines",
            line=dict(color="#C45D11", width=2.5),
            showlegend=False,
            hovertemplate="価格一致<br>金対比 %{x:.2f}%・定着確率 %{y:.1f}%<extra></extra>",
        )
        st.caption("橙線で現在評価と比較価格が一致します。各マスは1 BTCの現在評価（USD）です。")
    else:
        st.caption("価格一致線は格子の範囲外です。各マスは1 BTCの現在評価（USD）です。")
    # Keep amounts legible wherever the equality curve crosses a cell.
    for y, row in zip(probs, grid, strict=True):
        for x, value in zip(shares, row, strict=True):
            fig.add_annotation(
                x=x,
                y=y,
                text=f"{value:,.0f}",
                showarrow=False,
                font=dict(size=11, color="#142B42"),
                bgcolor="rgba(255,255,255,0.82)",
                borderpad=1,
                captureevents=False,
            )
    fig.update_xaxes(title="定着時の金対比（%）", tickvals=shares, range=[2.5, 35])
    fig.update_yaxes(title="定着確率（%）", tickvals=probs, range=[20, 100])
    fig.update_layout(height=300, margin=dict(t=5, l=0, b=0, r=5))
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


def _history(prices: pd.Series, s: Scenario) -> None:
    history = implied_history(prices, s)
    valid = history["required_share"].count()
    st.markdown("**固定仮定による再計算**")
    if not valid:
        st.caption("この仮定で必要金比率を逆算できる価格がありません。")
        return
    st.caption(
        f"終端 {prices.index[0]:%Y-%m-%d} 〜 {prices.index[-1]:%Y-%m-%d}（UTC）・有効{valid:,}点。現在の仮定を全期間に適用しています。"
    )
    fig = go.Figure(
        go.Scatter(
            x=history.index,
            y=history.required_share * 100,
            mode="lines",
            customdata=history.required_total / 1e12,
            hovertemplate="%{x|%Y-%m-%d %H:%M} UTC<br>必要金比率 %{y:.2f}%<br>必要総額 %{customdata:.3f}兆USD<extra></extra>",
        )
    )
    fig.add_hline(
        y=s.share * 100, line_dash="dot", annotation_text="入力値", annotation_position="top left"
    )
    fig.update_layout(height=255, yaxis_title="必要金比率（%）", margin=dict(t=20, l=0, b=0, r=5))
    st.plotly_chart(fig, width="stretch")


def _allocations(price: float, s: Scenario, v: Valuation) -> tuple[Allocation, ...]:
    st.caption(
        "金と独立した試算です。最終保有者ごとに重複のない資産を入力してください。採用率は資産残高ベースです。"
    )
    # The editor applies cumulative edits to a stable base. On re-entry after
    # navigation, seed the new widget from the last saved edits instead.
    key = f"btc_owners_{st.session_state.get('btc_editor_version', 0)}"
    if key not in st.session_state:
        st.session_state.btc_editor_base = st.session_state.get("btc_rows", _EMPTY_ROWS)
    rows = st.session_state.btc_editor_base
    frame = pd.DataFrame(
        [(r.name, r.assets / 1e12, r.adoption * 100, r.weight * 100) for r in rows],
        columns=["主体", "資産（兆USD）", "採用率（%）", "配分率（%）"],
    )
    edited = st.data_editor(
        frame,
        key=key,
        hide_index=True,
        disabled=["主体"],
        width="stretch",
        column_config={
            name: st.column_config.NumberColumn(
                required=True, min_value=0.0, max_value=100.0 if "率" in name else None
            )
            for name in frame.columns[1:]
        },
    )
    rows = tuple(
        Allocation(name, assets * 1e12, adopt / 100, weight / 100)
        for name, assets, adopt, weight in edited.itertuples(index=False, name=None)
    )
    total = allocation_total(rows)
    st.session_state.btc_rows = rows
    selected = st.selectbox("必要配分率を逆算する主体", [r.name for r in rows], key="btc_owner")
    owner = next(r for r in rows if r.name == selected)
    implied = (
        required_weight(v.required_total, rows, selected) if v.required_total is not None else None
    )
    if total:
        value = evaluate(price, replace(s, share=total / s.gold_usd)).value
        st.write(f"定着時の保有総額 {total / 1e12:,.3f}兆USD ・ 1 BTCの現在評価 {value:,.0f} USD")
    if v.required_total is None:
        st.caption(v.reasons["required_total"])
    elif not owner.assets or not owner.adoption:
        st.caption("対象資産または採用率がゼロのため、必要配分率を逆算できません。")
    elif implied is None:
        st.caption("ほかの主体の保有額を固定すると、必要配分率が0〜100%の範囲を外れます。")
    else:
        st.metric(f"{selected}の必要配分率", f"{implied:.2%}")
    return rows


def _settlement() -> None:
    one, two = st.columns(2)
    st.session_state.setdefault("btc_flow", 1.0)
    st.session_state.setdefault("btc_days", 1.0)
    annual = one.number_input(
        "年間の経済的移転額（兆USD）", min_value=0.0, step=0.1, key="btc_flow"
    )
    days = two.number_input("平均保有期間（日）", min_value=0.0, step=0.5, key="btc_days")
    st.metric(
        "決済に必要な平均残高（億USD）", f"{settlement_balance(annual * 1e12, days) / 1e8:,.2f}"
    )
    st.caption("移転額 × 保有日数 ÷ 365。用途が重なるため、定着時保有額には加算しません。")


def _set_example(active: bool) -> None:
    st.session_state.crypto_example = active


def render_valuation(price: float | None, prices: pd.Series, *, as_of: datetime) -> None:
    """Render a distinct example or the selected market endpoint, never auto-fill missing prices."""
    example = st.session_state.get("crypto_example", False)
    if example:
        st.info("計算例　仮定の価格で試算しています。保存した市場価格は使いません。")
        st.button("計算例を閉じる", key="btc_exit_example", on_click=_set_example, args=(False,))
    elif price is None or pd.isna(price):
        st.info("保存価格なし。BTCの終値を選択するか、仮定の価格で試算できます。")
        st.button("計算例を開く", key="btc_enter_example", on_click=_set_example, args=(True,))
        return
    with st.expander("評価の前提を変更", expanded=False):
        st.caption("入力はすべて仮定です。将来の金評価額・BTC供給は市場価格に連動しません。")
        if as_of >= _GOLD_AVAILABLE:
            st.caption(
                "[World Gold Council](https://www.gold.org/goldhub/data/how-much-gold) の参考値（2026年9月末、11月3日公表）　投資・準備用14兆USD、中央銀行分を除くと約8.5兆USD。"
            )
        if example:
            st.session_state.setdefault("btc_example_price", 47700.0)
            price = st.number_input(
                "仮定のBTC価格（USD）",
                min_value=0.01,
                step=1000.0,
                key="btc_example_price",
            )
        else:
            st.button(
                "仮定の価格で計算する", key="btc_enter_example", on_click=_set_example, args=(True,)
            )
        st.button("初期値に戻す", key="btc_reset", on_click=_reset)
        upload_key = f"btc_upload_{st.session_state.get('btc_upload_version', 0)}"
        st.file_uploader(
            "前提JSONを読み込む（v1、64 KiB以内）",
            type=["json"],
            key=upload_key,
            on_change=_import,
            args=(upload_key,),
        )
        if error := st.session_state.get("btc_import_error"):
            st.warning(error)
        try:
            s = _edit_scenario()
        except ValueError as exc:
            st.error(str(exc))
            return
    try:
        v = evaluate(price, s)
        _metrics(price, s, v, example=example)
        st.markdown("**定着時の規模と確率を変えた場合**")
        _heatmap(price, s)
        if not example and not prices.empty:
            _history(prices, s)
        with st.expander("保有主体から試算する"):
            rows = _allocations(price, s, v)
        with st.expander("決済のために必要な残高を試算する"):
            _settlement()
        st.download_button(
            "金評価と主体別の前提を保存",
            dump_scenario(s, rows),
            file_name="btc-scenario.json",
            mime="application/json",
            key="btc_download",
        )
    except ValueError as exc:
        st.error(str(exc))
