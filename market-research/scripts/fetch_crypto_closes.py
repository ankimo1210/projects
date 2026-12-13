"""Fetch one year's selected UTC and XNYS Coinbase USD closing hours."""

import argparse
import json
from datetime import UTC, date, datetime
from pathlib import Path

from market_research.coinbase import PRODUCTS, close_grid, ingest_closes
from market_research.fetch import FetchError, HttpClient
from market_research.storage import ResearchStore


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, required=True)
    parser.add_argument("--product", choices=PRODUCTS, required=True)
    parser.add_argument("--start", type=date.fromisoformat, required=True)
    parser.add_argument("--end", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    try:
        with ResearchStore(args.data_root) as store:
            snap = ingest_closes(
                store,
                args.product,
                args.start,
                args.end,
                client=HttpClient(),
                now=lambda: datetime.now(UTC),
            )
            started = datetime.fromisoformat(
                json.loads(store.read_raw(snap))["pages"][0]["started_at"]
            )
            expected = int((close_grid(args.start, args.end) <= started).sum().sum())
            n = len(store.snapshot_price_view(snap, snap.observed_at).bars)
    except FetchError as exc:
        print(json.dumps({"error": exc.category, "status": exc.status}))
        return 2
    except (ValueError, OSError) as exc:
        print(json.dumps({"error": type(exc).__name__}))
        return 2
    print(
        json.dumps(
            {
                "snapshot_id": snap.snapshot_id,
                "observed_at": snap.observed_at.isoformat(),
                "product": args.product,
                "bars": n,
                "missing": expected - n,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
