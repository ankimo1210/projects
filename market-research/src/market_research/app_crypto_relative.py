"""Relative price strength, historical percentiles and non-overlapping outcomes."""

from datetime import datetime

import numpy as np
import pandas as pd
import streamlit as st

from .app_crypto_attribution import plot_series
from .research.crypto.overview import after_last_exclusion
from .research.crypto.panel import Panel
from .research.crypto.relative import pair_history, similar_events


def _format(value, spec):
    return "—" if pd.isna(value) else format(value, spec)


def _events(history, end):
    rows, samples = [], []
    for side, label in (("low", "下位10%"), ("high", "上位10%")):
        for h in (5, 20):
            events = similar_events(history, end, side=side, horizon=h)
            delta = np.expm1(events["change"])
            if not events.empty:
                samples.append(
                    pd.DataFrame(
                        {
                            "分位": label,
                            "区間": h,
                            "開始": events.index,
                            "満了": events.maturity,
                            "変化率": delta,
                            "戻り方向": events.reverted,
                        }
                    ).reset_index(drop=True)
                )
            rows.append(
                {
                    "分位": label,
                    "区間": h,
                    "件数": len(events),
                    "中央値": delta.quantile(0.5),
                    "25%点": delta.quantile(0.25),
                    "75%点": delta.quantile(0.75),
                    "戻り方向の割合": events.reverted.mean(),
                }
            )
    if not samples:
        st.info("該当なし。満了済みで欠測のない事例が必要です。")
        return
    table = pd.DataFrame(rows)
    st.dataframe(
        table.style.format(
            {k: "{:+.2%}" for k in ("中央値", "25%点", "75%点")} | {"戻り方向の割合": "{:.1%}"},
            na_rep="—",
        ),
        hide_index=True,
        width="stretch",
    )
    with st.expander("個別の事例と満了日"):
        st.dataframe(
            pd.concat(samples, ignore_index=True).style.format({"変化率": "{:+.2%}"}),
            hide_index=True,
            width="stretch",
        )


def render_relative(panel: Panel, end: datetime, periods: int, *, window: int) -> None:
    st.subheader("価格比とβ調整後の差")
    names = ["ETH/BTC"]
    if panel.clock == "ny":
        names.extend(["BTC/GLD", "BTC/QQQ"])
        st.caption(
            "BTC/GLDは1 BTC相当のGLD口数です。金のオンス数や投資用金の評価総額比とは単位が異なります。"
        )
    years = st.radio("分位の参照期間（年）", [1, 3, 5], horizontal=True, key="crypto_years")
    histories = {}
    for box, name in zip(st.columns(len(names)), names, strict=True):
        a, b = name.split("/")
        h = pair_history(panel, a, b, years=years, window=window).loc[:end]
        histories[name] = h
        box.metric(name, _format(h.ratio.iloc[-1], ",.5f"), border=True)
        box.caption(
            f"過去{years}年分位　{_format(h.percentile.iloc[-1], '.1%')} ｜ {int(h.n.iloc[-1]):,} 件"
        )
    name = st.radio("詳細を見るペア", names, horizontal=True, key="crypto_pair")
    a, b = name.split("/")
    h = histories[name]
    row = h.iloc[-1]
    if pd.isna(row.ratio):
        st.warning("選択日の両方の終値がそろっていません。")
    if row.rank_excluded:
        st.caption(
            "除外区間をまたぐため分位を保留しています。区間終了日から参照期間を数え直します。"
        )
    elif pd.isna(row.percentile):
        st.caption("分位は当日を除く指定期間の履歴があり、観測率80%以上で算出します。")
    display = h.loc[pd.Timestamp(end).normalize() - pd.DateOffset(years=years) :]
    prices = after_last_exclusion(panel, display, [a, b])
    if prices.ratio.notna().any():
        plot_series(prices[["ratio"]].rename(columns={"ratio": name}), unit=name, key="pair_ratio")
    if display.percentile.notna().any():
        plot_series(
            display[["percentile"]], unit="過去分位", key="pair_rank", percent=True, height=185
        )
    interval = h.tail(periods)
    legs = interval[["r_a", "r_b", "adjusted"]].sum(min_count=periods)
    one, two, three, four = st.columns(4)
    one.metric(f"{a} 騰落率", _format(np.expm1(legs.r_a), "+.2%"))
    two.metric(f"{b} 騰落率", _format(np.expm1(legs.r_b), "+.2%"))
    three.metric(f"対{b} β", _format(row.beta, ".3f"))
    four.metric("β調整差（対数 × 100）", _format(100 * legs.adjusted, "+.2f"))
    st.caption(
        f"直近{periods}区間。各日の{a}対数変化から、直前{window}有効区間のβ × {b}対数変化を引いて合計します。βは終了日の推定値です。"
    )
    if display.adjusted.notna().any():
        plot_series(
            display[["adjusted"]] * 100, unit="1区間の調整差 × 100", key="pair_adjusted", height=210
        )
    st.markdown("#### 上下10%に入った後の変化")
    st.caption(
        "同じ方向・同じ長さの重複する期間を除き、選択日までに満了した事例を集計。低位からの上昇、高位からの下落を戻り方向とします。少数例から平均回帰を断定できません。"
    )
    _events(h, end)
