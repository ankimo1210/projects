"""Display log-return attribution without altering the selected sample."""

from datetime import datetime

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .research.crypto.attribution import Attribution, score, summarize

NAMES = {
    "intercept": "切片",
    "QQQ": "米株 QQQ",
    "GLD": "金 GLD",
    "DFII10": "実質金利",
    "DTWEXBGS": "広義ドル",
    "peers": "比較3銘柄",
    "residual": "残差",
}
PALETTE = ["#087F75", "#507DB5", "#B67719", "#8D62BC", "#C64E5D", "#63788F"]


def largest_residual(parts: pd.DataFrame, end: datetime, periods: int) -> pd.Timestamp | None:
    window = parts.loc[:end, "residual"].tail(periods)
    if len(window) != periods or window.isna().any() or window.index[-1] != end:
        return None
    return window.abs().iloc[::-1].idxmax()


def waterfall(total: pd.Series) -> go.Figure:
    values = total.to_list()
    fig = go.Figure(
        go.Waterfall(
            x=[*[NAMES[c] for c in total.index], "実績"],
            y=[*(total * 100), 0],
            measure=["relative"] * len(total) + ["total"],
            text=[f"{x * 100:+.2f}" for x in [*values, sum(values)]],
            textposition="outside",
            cliponaxis=False,
            decreasing={"marker": {"color": "#BE5361"}},
            increasing={"marker": {"color": PALETTE[0]}},
            totals={"marker": {"color": PALETTE[1]}},
            connector={"line": {"color": "#8994A3", "width": 1}},
            hovertemplate="%{x}　%{text}<extra></extra>",
        )
    )
    fig.update_layout(
        margin=dict(t=40, b=25, l=10, r=10),
        height=330,
        yaxis_title="対数変化 × 100",
        showlegend=False,
    )
    return fig


def plot_series(data: pd.DataFrame, *, unit: str, key: str, percent=False, height=280) -> None:
    """Use an explicit gap at missing observations and retain the exact UTC endpoint."""
    fig = go.Figure()
    for name, color in zip(data.columns, PALETTE, strict=False):
        fig.add_scatter(
            x=data.index,
            y=data[name],
            name=str(name),
            mode="lines",
            line=dict(color=color, width=2),
            connectgaps=False,
            hovertemplate="%{y:.2%}<extra>%{fullData.name}</extra>"
            if percent
            else "%{y:,.4f}<extra>%{fullData.name}</extra>",
        )
    fig.update_layout(
        height=height,
        margin=dict(t=5, b=5, l=5, r=5),
        hovermode="x unified",
        legend=dict(orientation="h", y=1.05, yanchor="bottom"),
        yaxis_title=unit,
        showlegend=len(data.columns) > 1,
    )
    if percent:
        fig.update_yaxes(tickformat=".1%")
    st.plotly_chart(fig, key=key, width="stretch", config={"displayModeBar": False})


def render_attribution(result: Attribution, target: str, end: datetime, periods: int) -> None:
    total = summarize(result, end, periods)
    diagnostics = result.diagnostics.loc[:end]
    recent = diagnostics.tail(252)
    st.subheader(f"{target}の変動要因")
    st.caption(
        "前の区間までの係数と当日の他市場の変動を使った事後説明。残差には観測漏れや推定誤差も含まれます。"
    )
    if total.isna().any():
        reasons = diagnostics.tail(periods)["reason"]
        st.warning(
            "期間の寄与を算出できません。"
            + " / ".join(list(reasons[reasons != ""].unique()[:3]) or ["履歴不足"])
        )
    else:
        actual = total.sum()
        left, mid, right = st.columns(3)
        left.metric("単純騰落率", f"{np.expm1(actual):+.2%}")
        mid.metric("モデル部分（対数 × 100）", f"{100 * (actual - total.residual):+.2f}")
        right.metric("残差（対数 × 100）", f"{100 * total.residual:+.2f}")
        st.plotly_chart(waterfall(total), width="stretch", config={"displayModeBar": False})
        st.caption(f"直近{periods}区間の対数変化を合計。単純騰落率は対数変化の合計から換算します。")
    st.markdown("#### モデル別の説明力")
    models = ("M0", "M1", "M2") if "peers" in result.parts else ("M0", "M1")
    stats = score(recent, models)
    st.caption(
        f"終了日までの{len(recent)}区間で比較。共通の評価日 {int(stats.n.iloc[0])} 件。過去平均と比べた二乗誤差の減少率は負にもなります。"
    )
    if stats.n.iloc[0]:
        names = {
            "M0": "M0　過去平均",
            "M1": "M1　米株・金" + ("・金利・ドル" if "DFII10" in result.parts else ""),
            "M2": "M2　M1＋比較3銘柄",
        }
        frame = stats.rename(
            index=names,
            columns={
                "n": "件数",
                "rmse": "誤差の大きさ（RMSE）",
                "improvement": "二乗誤差の減少率",
            },
        )
        st.dataframe(
            frame.style.format(
                {"誤差の大きさ（RMSE）": "{:.3%}", "二乗誤差の減少率": "{:.2%}"}, na_rep="—"
            ),
            width="stretch",
        )
        if "M2" in models:
            delta = stats.loc["M2", "improvement"] - stats.loc["M1", "improvement"]
            if pd.notna(delta):
                st.caption(
                    f"M2による改善幅 {100 * delta:+.2f} ポイント。SOL・ADA・XRPの等ウェイト対数変化からM1との共動を除いています。"
                )
        # Rolling error reduction, with common valid dates and an explicit missing-day gap.
        sample = diagnostics[["actual", *models]]
        valid = sample.notna().all(axis=1)
        squared = sample[list(models)].sub(sample.actual, axis=0).pow(2).where(valid, axis=0)
        error = squared.rolling(252, min_periods=30).sum()
        improvement = 1 - error.drop(columns="M0").div(error.M0.where(error.M0 > 0), axis=0)
        if improvement.notna().any().any():
            st.caption("二乗誤差の減少率の推移｜直近252区間・共通30件以上")
            plot_series(
                improvement.where(valid, axis=0).tail(504),
                unit="減少率",
                key="score_history",
                percent=True,
            )
    else:
        st.info("同一の評価日がありません。入力系列と推定窓を確認してください。")
    history = result.parts.loc[:end, "residual"].tail(252)
    if history.notna().any():
        st.markdown("#### 累積残差と感応度")
        st.caption("直近252区間。欠測後は累積をゼロから再開します。")
        cumulative = history.groupby(history.isna().cumsum()).cumsum()
        plot_series(
            cumulative.to_frame("累積残差") * 100, unit="対数変化 × 100", key="residual_history"
        )
        betas = result.betas.loc[:end].tail(252).drop(columns=["intercept"])
        ordinary = betas.drop(columns=["DFII10"], errors="ignore").rename(columns=NAMES)
        plot_series(ordinary, unit="係数", key="beta_history")
        if "DFII10" in betas:
            st.caption(
                "実質金利の1bp上昇に対する対数変化。金利とドルは経済日で対応付けるため、観測時刻はNY引けと異なる場合があります。"
            )
            plot_series(
                betas[["DFII10"]].rename(columns=NAMES) * 100,
                unit="対数変化 × 100 / bp",
                key="rate_beta_history",
                height=210,
            )
    with st.expander("日別の寄与・推定期間と欠測理由"):
        st.caption("各寄与と実績は対数変化（小数）。時刻はUTC。")
        st.dataframe(
            result.parts.loc[:end].rename(columns=NAMES).join(diagnostics).iloc[::-1],
            width="stretch",
        )
