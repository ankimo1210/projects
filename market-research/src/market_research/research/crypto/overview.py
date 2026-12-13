"""Period returns and conditional valuation at a common endpoint."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

import numpy as np
import pandas as pd

from .valuation import Scenario, evaluate

if TYPE_CHECKING:
    from .panel import Panel


def after_last_exclusion(panel: Panel, frame: pd.DataFrame, assets: list[str]) -> pd.DataFrame:
    """Start level comparisons on the new side of an unresolved price discontinuity."""
    if frame.empty or panel.issues.empty:
        return frame
    issues = panel.issues
    breaks = issues.loc[
        issues.asset.isin(assets)
        & issues.reason.str.startswith("区間除外")
        & (issues.end <= frame.index[-1]),
        "end",
    ]
    return frame if breaks.empty else frame.loc[breaks.max() :]


def overview(panel: Panel, end: datetime, periods: int) -> pd.DataFrame:
    if periods < 1 or end not in panel.levels.index:
        raise ValueError("集計期間・終了時刻を確認してください。")
    prices = panel.levels.loc[:end].drop(columns=["DTWEXBGS", "DFII10"], errors="ignore")
    changes = panel.changes.loc[:end, prices.columns].tail(periods)
    counts = changes.count()
    return pd.DataFrame(
        {
            "close": prices.iloc[-1],
            "change": np.expm1(changes.sum(min_count=periods)),
            "latest": prices.apply(lambda column: column.last_valid_index()),
            "n": counts,
            "reason": np.where(counts < periods, "対象区間に欠測・除外または履歴不足", ""),
        }
    )


def implied_history(prices: pd.Series, s: Scenario) -> pd.DataFrame:
    rows = []
    for price in prices:
        if pd.isna(price):
            rows.append((np.nan, np.nan))
        else:
            v = evaluate(float(price), s)
            rows.append((v.required_total, v.required_share))
    return pd.DataFrame(
        rows, index=prices.index, columns=["required_total", "required_share"], dtype=float
    )
