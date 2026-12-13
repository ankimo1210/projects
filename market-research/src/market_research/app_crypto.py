"""Offline workspace for synchronized crypto and traditional asset snapshots."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING

import pandas as pd
import streamlit as st

from .app_crypto_attribution import largest_residual, plot_series, render_attribution
from .app_crypto_valuation import current_scenario, render_valuation
from .research.crypto.attribution import attribute
from .research.crypto.overview import after_last_exclusion, overview
from .research.crypto.panel import CRYPTO, MACRO, ExclusionError
from .research.crypto.relative import pair_history
from .research.crypto.valuation import evaluate
from .storage import ResearchStore, Snapshot

if TYPE_CHECKING:
    from .research.crypto.panel import Panel

ROLES = {
    "CRYPTO:BTC-USD": "BTC",
    "CRYPTO:ETH-USD": "ETH",
    "XNAS:QQQ": "QQQ",
    "XNYS:GLD": "GLD",
    "DFII10": "DFII10",
    "DTWEXBGS": "DTWEXBGS",
    "CRYPTO:SOL-USD": "SOL",
    "CRYPTO:ADA-USD": "ADA",
    "CRYPTO:XRP-USD": "XRP",
}
VIEWS = ("概況", "評価・逆算", "変動要因", "相対価格")


def _choices(snapshots):
    available = {}
    for sid, snap in snapshots.items():
        key = snap.key
        asset = ROLES.get(key.identity)
        if not asset:
            continue
        if key.dataset == "macro":
            if key.provider != "alfred" or asset not in ("DFII10", "DTWEXBGS"):
                continue
        elif key.dataset != "prices" or key.currency != "USD" or key.adjustment != "raw":
            continue
        elif (key.provider, key.interval) != (
            ("coinbase", "1h") if key.identity.startswith("CRYPTO:") else ("yfinance", "1d")
        ):
            continue
        try:
            meta = json.loads(key.request_json)
            start, end = date.fromisoformat(meta["start"]), date.fromisoformat(meta["end"])
        except (KeyError, ValueError, TypeError):
            continue
        if start <= end:
            available[sid] = (asset, start, end)
    return available


def _preferred(available, snapshots):
    """Keep long histories ahead of short probes, preferring newer revisions on ties."""

    def priority(sid):
        _, start, end = available[sid]
        return end - start, snapshots[sid].observed_at, sid

    chosen = []
    skipped = 0
    for sid in sorted(available, key=priority, reverse=True):
        asset, start, end = available[sid]
        overlaps = [
            old
            for old in chosen
            if available[old][0] == asset
            and (asset in MACRO or (available[old][2] >= start and available[old][1] <= end))
        ]
        if not overlaps:
            chosen.append(sid)
        elif all(snapshots[old].observed_at < snapshots[sid].observed_at for old in overlaps):
            skipped += 1
    return chosen, skipped


def _select_latest(available, snapshots):
    chosen, _ = _preferred(available, snapshots)
    st.session_state.crypto_ids = chosen
    st.session_state.crypto_example = False
    st.session_state.crypto_view = "概況"


def _example():
    st.session_state.crypto_example = True
    st.session_state.crypto_view = "評価・逆算"


def _go_to_day(day):
    st.session_state.update(crypto_view="変動要因", crypto_end=day, crypto_periods=1)


def _select(snapshots):
    choices = _choices(snapshots)
    if st.session_state.pop("crypto_latest_requested", False) and choices:
        _select_latest(choices, snapshots)
    if choices:
        st.sidebar.button(
            "履歴の長い版を選択",
            key="crypto_latest",
            on_click=_select_latest,
            args=(choices, snapshots),
            type="primary",
            width="stretch",
        )

    def label(sid):
        name, start, end = choices[sid]
        return f"{name}　{start} ～ {end}　{sid[:8]}"

    if not set(st.session_state.get("crypto_ids", ())).issubset(choices):
        st.session_state.pop("crypto_ids", None)
        st.sidebar.warning("基準時刻または保存先が変わり、選択版を解除しました。")
    with st.sidebar.expander("利用する保存版", expanded=False):
        selected = st.multiselect(
            "銘柄・期間・版ID",
            options=sorted(choices, key=label),
            format_func=label,
            key="crypto_ids",
        )
        st.caption(
            "自動選択は取得期間の長さを優先し、同じ長さなら新しい版を使います。価格は重ならない年をまとめ、マクロは各1版を選びます。"
        )
    if not selected:
        return {}, choices
    ids = {}
    for sid in selected:
        asset, _, _ = choices[sid]
        ids.setdefault(asset, []).append(sid)
    st.sidebar.caption(f"選択中　{len(selected)}版 ｜ " + "・".join(sorted(ids)))
    preferred, skipped = _preferred(choices, snapshots)
    if skipped and set(selected) == set(preferred):
        st.sidebar.caption(
            f"短い新版 {skipped}件を見送りました。「利用する保存版」で変更できます。"
        )
    return {k: tuple(v) for k, v in ids.items()}, choices


def _exclusions(clock, ids):
    with st.sidebar.expander("ETFの異常区間を除外（NY引け）"):
        lines = st.text_area(
            "銘柄、終了日、理由を1行ずつ入力",
            placeholder="QQQ,2026-01-05,分割を調査中",
            key="crypto_exclusions",
        )
    if clock != "ny":
        return {}
    result = {}
    for row in lines.splitlines():
        if not row.strip():
            continue
        fields = [x.strip() for x in row.split(",", 2)]
        if len(fields) != 3 or fields[0] not in ("QQQ", "GLD") or not fields[2]:
            raise ExclusionError("例の形式で銘柄・終了日・理由を指定してください。")
        try:
            day = date.fromisoformat(fields[1])
            if day.isoformat() != fields[1]:
                raise ValueError
        except ValueError:
            raise ExclusionError("終了日は YYYY-MM-DD で入力してください。") from None
        if fields[0] not in ids:
            raise ExclusionError(f"{fields[0]} の保存版を選択してください。")
        result[fields[0], day] = fields[2]
    return result


def _panel(store, ids, choices, as_of, clock):
    context = (str(store.root), ids, as_of)
    previous = st.session_state.get("_crypto_valid_exclusions")
    last = previous[1] if previous and previous[0] == context else {}
    try:
        exclusions = _exclusions(clock, ids)
        panel = _checked_panel(store, ids, choices, as_of, clock, exclusions)
    except ExclusionError as error:
        st.sidebar.error(
            f"除外指定を反映できません。{error} 直前の有効な指定（{len(last)}件）を維持しています。"
        )
        panel = _checked_panel(store, ids, choices, as_of, clock, last)
    else:
        if clock == "ny":
            st.session_state._crypto_valid_exclusions = (context, exclusions)
    return panel


def _checked_panel(store, ids, choices, as_of, clock, exclusions):
    from .research.crypto.panel import build_panel

    # Recheck the immutable raw files, including previously rejected ones. Recovery
    # invalidates the cache, whereas a persistent fault leaves healthy series intact.
    active, warnings = {}, []
    for name, group in ids.items():
        if clock == "utc" and name not in CRYPTO:
            continue
        try:
            for sid in group:
                store.get_snapshot(sid)
        except (ValueError, OSError) as error:
            warnings.append(f"{name} ({sid}) の版は利用できません。{error}")
        else:
            active[name] = group
    if not active:
        for message in warnings:
            st.warning(message)
        return None
    signature = (str(store.root), active, as_of, clock, tuple(warnings), exclusions)
    previous = st.session_state.get("_crypto_signature")
    if signature == previous and not st.session_state.get("_crypto_retry_read", False):
        for message in st.session_state._crypto_warnings:
            st.warning(message)
        return st.session_state._crypto_panel
    invalid = st.session_state.get("_crypto_invalid_exclusion")
    if invalid and invalid[0] == signature:
        raise ExclusionError(invalid[1])

    def load(selection):
        spans = [choices[sid] for group in selection.values() for sid in group]
        try:
            return build_panel(
                store,
                selection,
                start=min(row[1] for row in spans),
                end=max(row[2] for row in spans),
                as_of=as_of,
                clock=clock,
                exclusions=exclusions,
            )
        except ExclusionError as error:
            st.session_state._crypto_invalid_exclusion = (signature, str(error))
            raise

    retry_read = False
    with st.spinner("保存版と取引時刻を照合しています"):
        try:
            panel = load(active)
        except ExclusionError:
            raise
        except (ValueError, OSError):
            # Recompute bounds from usable editions only. Never silently replace a rejected edition.
            valid = {}
            for name, group in active.items():
                try:
                    load({name: group})
                except ExclusionError:
                    raise
                except (ValueError, OSError) as error:
                    # A read that failed after raw validation may recover with the same signature.
                    retry_read |= isinstance(error, OSError)
                    warnings.append(f"{name} の版は利用できません。{error}")
                else:
                    valid[name] = group
            if not valid or len(valid) == len(active):
                raise
            panel = load(valid)
    for message in warnings:
        st.warning(message)
    st.session_state._crypto_warnings = warnings
    st.session_state._crypto_retry_read = retry_read
    st.session_state._crypto_panel = panel
    st.session_state._crypto_signature = signature
    if previous is None or previous[:-1] != signature[:-1]:
        st.session_state.pop("crypto_end", None)
    return panel


def _model_controls():
    target = st.sidebar.radio("対象", ["BTC", "ETH"], horizontal=True, key="crypto_target")
    window = st.sidebar.radio("推定窓（有効区間）", [252, 90], horizontal=True, key="crypto_window")
    macro = st.sidebar.checkbox("実質金利とドルを含める", key="crypto_macro")
    peers = st.sidebar.checkbox("比較3銘柄との共動を含める", key="crypto_peers")
    return dict(target=target, window=window, macro=macro, peers=peers)


def _market_summary(panel: Panel, end, periods, model):
    summary = overview(panel, end, periods)
    history = panel.levels.loc[:end]
    left, right, third, fourth = st.columns(4)
    for name, box in (("BTC", left), ("ETH", right)):
        if name not in summary.index or pd.isna(summary.loc[name, "close"]):
            box.metric(f"{name} / USD", "—", border=True)
            continue
        point = summary.loc[name]
        box.metric(
            f"{name} / USD",
            f"{point.close:,.2f}",
            None if pd.isna(point.change) else f"{point.change:+.2%}",
            border=True,
        )
    scenario = current_scenario()
    price = history["BTC"].iloc[-1] if "BTC" in history else None
    needed = None if pd.isna(price) else evaluate(price, scenario).required_total
    third.metric(
        "必要な定着時総額", "—" if needed is None else f"{needed / 1e12:.2f} 兆USD", border=True
    )
    relative = pair_history(panel, "ETH", "BTC", years=1, window=model["window"]).loc[end]
    fourth.metric(
        "ETH/BTC 過去1年分位",
        "—" if pd.isna(relative.percentile) else f"{relative.percentile:.1%}",
        border=True,
    )
    st.caption(
        f"BTCの仮定　{scenario.years}年後に定着する確率 {scenario.probability:.1%} ｜ 年割引率 {scenario.discount:.1%} ｜ 供給 {scenario.supply / 1e6:g}百万枚　　分位の参考件数 {int(relative.n)}"
    )
    common = (
        history.reindex(columns=["BTC", "ETH", "QQQ", "GLD"]).dropna(axis=1, how="all").tail(91)
    )
    if not common.empty:
        st.markdown("#### 価格の推移")
        recent = after_last_exclusion(panel, common, list(common.columns))
        if len(recent) < len(common):
            st.caption("除外したETFの区間をまたがないよう、基準日を区間終了日以降に変更しました。")
            common = recent
        complete = common.dropna()
        if not complete.empty:
            first = complete.index[0]
            st.caption(
                f"直近90区間のうち {first:%Y-%m-%d %H:%M} UTC の終値を100に換算。分配金を含みません。"
            )
            plot_series(
                common.loc[first:] / common.loc[first] * 100, unit="基準値 100", key="market_chart"
            )
        else:
            st.info("同時点の終値がそろう日がありません。")
    if panel.clock == "ny":
        result = attribute(panel, **model)
        target = model["target"]
        day = largest_residual(result.parts, end, periods)
        if day is not None:
            with st.container(border=True):
                a, b = st.columns([3, 1], vertical_alignment="center")
                residual = result.parts.loc[day, "residual"] * 100
                a.markdown(
                    f"**{target}の残差が最も大きい日　{day:%Y-%m-%d}**　　{residual:+.2f}（対数変化 × 100）"
                )
                a.caption(
                    f"選択した{periods}区間で比較。残差はこのモデルで説明できなかった部分です。"
                )
                b.button(
                    "この日の要因を見る",
                    key="crypto_residual",
                    on_click=_go_to_day,
                    args=(day,),
                    width="stretch",
                )
        else:
            reason = result.diagnostics.loc[:end, "reason"].tail(periods)
            st.info(
                "残差の比較は保留中です。"
                + " / ".join(list(reason[reason != ""].unique()[:2]) or ["履歴不足"])
            )
    shown = summary.rename(
        columns={
            "close": "終値（USD）",
            "change": "期間騰落率",
            "latest": "最終有効時刻（UTC）",
            "n": "有効区間",
            "reason": "備考",
        }
    )
    st.dataframe(
        shown.style.format({"終値（USD）": "{:,.4f}", "期間騰落率": "{:+.2%}"}, na_rep="—"),
        width="stretch",
    )


def render_crypto_app(
    store: ResearchStore, snapshots: dict[str, Snapshot], *, as_of: datetime
) -> None:
    st.subheader("暗号資産の価格分析")
    ids, choices = _select(snapshots)
    view = st.radio(
        "分析画面", VIEWS, horizontal=True, key="crypto_view", label_visibility="collapsed"
    )
    panel = None
    if ids:
        clock = (
            "ny"
            if st.sidebar.radio(
                "取引時刻", ("NY引け", "UTC日末"), horizontal=True, key="crypto_clock"
            )
            == "NY引け"
            else "utc"
        )
        try:
            panel = _panel(store, ids, choices, as_of, clock)
        except (ValueError, OSError) as error:
            st.warning(f"保存版を確認してください。{error}")
    if panel is None or panel.levels.empty:
        if view == "評価・逆算":
            render_valuation(None, pd.Series(dtype=float), as_of=as_of)
            return
        st.info(
            "保存価格なし。サイドバーで版を選択してください。データがなくても評価の計算例を試せます。"
        )
        st.button("計算例を開く", on_click=_example, key="crypto_open_example", type="primary")
        with st.expander("データを準備するには"):
            st.markdown(
                "WSLでリポジトリルートから実行し、同じ保存先で版を選択します。取得の手順は market-research のデータ取得ガイドを参照してください。"
            )
            st.code(
                "uv run --no-sync python market-research/scripts/fetch_crypto_closes.py --data-root _data/market-research/crypto --product BTC-USD --start 2026-03-02 --end 2026-03-15",
                language="bash",
            )
        return
    clock = panel.clock
    model = _model_controls()
    shift = timedelta(days=int(clock == "utc"))
    options = list(panel.levels.index[::-1])
    left, right = st.columns([2, 3])
    end = left.selectbox(
        "終了日", options, key="crypto_end", format_func=lambda t: (t - shift).strftime("%Y-%m-%d")
    )
    periods = right.radio(
        "表示する区間数", (1, 5, 20), index=1, key="crypto_periods", horizontal=True
    )
    basis = "米国引け・252営業日" if clock == "ny" else "UTC日末・365日"
    st.caption(f"{basis} ｜ 最終時刻 {end:%Y-%m-%d %H:%M} UTC ｜ USD建て ｜ 保存履歴による事後分析")
    if view == "概況":
        _market_summary(panel, end, periods, model)
    elif view == "評価・逆算":
        prices = panel.levels.loc[:end].get("BTC", pd.Series(dtype=float))
        render_valuation(None if prices.empty else prices.iloc[-1], prices, as_of=as_of)
    elif view == "変動要因":
        if clock == "ny":
            render_attribution(attribute(panel, **model), model["target"], end, periods)
        else:
            st.info("米株・金と同じ時刻で分析するため、取引時刻をNY引けにしてください。")
    else:
        from .app_crypto_relative import render_relative

        render_relative(panel, end, periods, window=model["window"])
    with st.expander("データの出典・対象日と欠測"):
        st.caption(
            f"版の取得・公表期限 {as_of:%Y-%m-%d %H:%M:%S} UTC ｜ 価格は未調整。マクロは選択時点までの改定を反映し、経済日に対応付けます。"
        )
        chosen = panel.levels.loc[:end]
        latest = chosen.apply(lambda x: x.last_valid_index())
        st.dataframe(
            pd.DataFrame({"最終有効時刻": latest, "有効件数": chosen.count()}), width="stretch"
        )
        common = chosen.dropna()
        st.caption(
            "全系列がそろう最終時刻　"
            + ("該当なし" if common.empty else f"{common.index[-1]:%Y-%m-%d %H:%M} UTC")
        )
        st.dataframe(panel.sources, hide_index=True, width="stretch")
        issues = panel.issues
        if not issues.empty:
            issues = issues.loc[issues["end"] <= end]
        st.caption(f"欠測・除外　{len(issues):,} 件")
        if len(issues):
            st.dataframe(issues, hide_index=True, width="stretch")
        st.dataframe(chosen.iloc[::-1], width="stretch")
