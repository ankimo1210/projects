"""Retrospective close-to-close decomposition with strictly prior rolling fits."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal

import numpy as np
import pandas as pd

if TYPE_CHECKING:
    from .panel import Panel


@dataclass(frozen=True, slots=True)
class Attribution:
    parts: pd.DataFrame
    betas: pd.DataFrame
    diagnostics: pd.DataFrame


def _check_axis(index: pd.Index) -> None:
    if (
        not isinstance(index, pd.DatetimeIndex)
        or index.tz is None
        or not index.is_unique
        or not index.is_monotonic_increasing
        or index.hasnans
    ):
        raise ValueError("時刻にはタイムゾーン付き・重複のない昇順の索引が必要です。")


def _past_rows(valid: np.ndarray, window: int):
    """Last window valid positions in the preceding 2*window intervals, excluding t."""
    positions = np.flatnonzero(valid)
    cut = np.searchsorted(positions, np.arange(len(valid)))
    for i, stop in enumerate(cut):
        prior = positions[max(0, stop - window) : stop]
        yield prior[prior >= i - 2 * window]


def attribute(
    panel: Panel,
    target: Literal["BTC", "ETH"],
    *,
    window: int,
    macro: bool,
    peers: bool,
) -> Attribution:
    """Fit M1 first, assigning only the orthogonal peer component to M2."""
    if panel.clock != "ny" or target not in ("BTC", "ETH") or window not in (90, 252):
        raise ValueError("NY引けのBTC・ETHと90または252区間を指定してください。")
    index = panel.changes.index
    _check_axis(index)
    factors = ["QQQ", "GLD"]
    if macro:
        factors.extend(["DFII10", "DTWEXBGS"])
    inputs = [target, *factors, *(["SOL", "ADA", "XRP"] if peers else [])]
    terms = ["intercept", *factors, *(["peers"] if peers else [])]
    values = panel.changes.reindex(columns=inputs).to_numpy(dtype=float, na_value=np.nan)
    usable = np.isfinite(values)
    actual = values[:, 0]
    design = np.column_stack((np.ones(len(index)), values[:, 1 : 1 + len(factors)]))
    if peers:
        peer_returns = values[:, -3:].mean(axis=1)

    n = len(index)
    parts = np.full((n, len(terms) + 1), np.nan)
    betas = np.full((n, len(terms)), np.nan)
    fits = np.full((n, 3), np.nan)
    counts = np.zeros(n, dtype=int)
    starts, ends, reasons = [pd.NaT] * n, [pd.NaT] * n, [""] * n
    valid = usable.all(axis=1)
    for i, rows in enumerate(_past_rows(valid, window)):
        counts[i] = len(rows)
        if len(rows):
            starts[i], ends[i] = index[rows[0]], index[rows[-1]]
        if not valid[i]:
            missing = [col for col, ok in zip(inputs, usable[i], strict=True) if not ok]
            reasons[i] = "当日入力欠測 " + "・".join(missing)
            continue
        if len(rows) < window:
            reasons[i] = f"履歴不足（{len(rows)}/{window}区間）"
            continue
        x, y = design[rows], actual[rows]
        if (np.ptp(x[:, 1:], axis=0) == 0).any():
            reasons[i] = "説明変数の分散がゼロ"
            continue
        # M0, M1, and optionally M2 always use the same valid training rows.
        response = np.column_stack((y, peer_returns[rows])) if peers else y[:, None]
        coef, _, rank, _ = np.linalg.lstsq(x, response, rcond=None)
        if rank < x.shape[1]:
            reasons[i] = "説明変数のランク不足"
            continue
        beta = coef[:, 0]
        inputs_today = design[i]
        fits[i, :2] = (y.mean(), inputs_today @ beta)
        if peers:
            gamma = coef[:, 1]
            unique = peer_returns[rows] - x @ gamma
            if np.var(unique) <= np.finfo(float).eps * max(1.0, np.var(peer_returns[rows])):
                reasons[i] = "比較3銘柄の独立した変動が不足"
                continue
            slope = (unique @ (y - x @ beta)) / (unique @ unique)
            beta = np.append(beta, slope)
            inputs_today = np.append(inputs_today, peer_returns[i] - inputs_today @ gamma)
            fits[i, 2] = inputs_today @ beta
        betas[i] = beta
        parts[i, :-1] = beta * inputs_today
        parts[i, -1] = actual[i] - fits[i, 2 if peers else 1]
        if not np.isclose(parts[i].sum(), actual[i], atol=1e-10, rtol=0):
            raise ArithmeticError("寄与の合計と実績が一致しません。")

    diagnostics = pd.DataFrame(fits, index=index, columns=["M0", "M1", "M2"])
    diagnostics["actual"] = actual
    diagnostics["train_start"] = pd.to_datetime(starts, utc=True)
    diagnostics["train_end"] = pd.to_datetime(ends, utc=True)
    diagnostics["n"] = counts
    diagnostics["reason"] = reasons
    return Attribution(
        pd.DataFrame(parts, index=index, columns=[*terms, "residual"]),
        pd.DataFrame(betas, index=index, columns=terms),
        diagnostics,
    )


def score(diagnostics: pd.DataFrame, models: tuple[str, ...]) -> pd.DataFrame:
    """Compare held-out explanations to M0 on exactly the same dates."""
    if not models or len(set(models)) != len(models) or not set(models) <= {"M0", "M1", "M2"}:
        raise ValueError("比較モデルにはM0・M1・M2を重複なく指定してください。")
    columns = list(dict.fromkeys(("M0", *models)))
    values = diagnostics[["actual", *columns]].to_numpy(dtype=float, na_value=np.nan)
    sample = values[np.isfinite(values).all(axis=1)]
    out = pd.DataFrame(index=columns)
    out["n"] = len(sample)
    out["rmse"] = np.nan
    out["improvement"] = np.nan
    if len(sample):
        mse = np.square(sample[:, 1:] - sample[:, :1]).mean(axis=0)
        out["rmse"] = np.sqrt(mse)
        if mse[0] > 0:
            out["improvement"] = 1.0 - mse / mse[0]
    return out.loc[list(models)]


def summarize(result: Attribution, end: datetime, periods: int) -> pd.Series:
    """Sum consecutive log contributions only for a complete selected range."""
    if not isinstance(periods, int) or isinstance(periods, bool) or periods < 1:
        raise ValueError("期間は正の整数で指定してください。")
    index = result.parts.index
    _check_axis(index)
    if pd.Timestamp(end).tz is None:
        raise ValueError("終了時刻にタイムゾーンが必要です。")
    stop = index.searchsorted(end, side="right")
    if stop >= periods and index[stop - 1] == end:
        selected = result.parts.iloc[stop - periods : stop]
        if np.isfinite(selected.to_numpy(dtype=float)).all():
            return selected.sum()
    return pd.Series(np.nan, index=result.parts.columns, dtype=float)
