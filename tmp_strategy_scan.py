import itertools
import json
from pathlib import Path

import pandas as pd

from nifty_bot.app import load_config, run_backtest_engine, config


def main():
    load_config()

    spot_path = Path("data/dhan/nifty_spot_5m.csv")
    df = pd.read_csv(spot_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    df = df.dropna(subset=["timestamp"]).sort_values("timestamp")
    from_date = df["timestamp"].dt.date.min().isoformat()
    to_date = df["timestamp"].dt.date.max().isoformat()
    day_count = int(df["timestamp"].dt.date.nunique())

    grid = {
        "strike_type": ["ATM", "1OTM", "2OTM", "1ITM"],
        "signal_logic": ["AND", "OR", "2of3"],
        "use_breakout": [True, False],
        "use_rsi": [True, False],
        "use_ma": [True, False],
        "sl_pct": [10, 15, 20],
        "tp_pct": [30, 50, 70],
        "trailing_sl_pct": [0, 1, 3],
        "max_daily_loss_pct": [10, 15, 20],
        "ma_fast": [5, 9],
        "ma_slow": [20, 30],
        "breakout_bars": [20, 30],
        "rsi_overbought": [65, 70],
        "rsi_oversold": [30, 35],
    }

    base = {
        "from_date": from_date,
        "to_date": to_date,
        "capital": config.get("initial_capital"),
        "lot_size": config.get("lot_size"),
        "option_type": config.get("option_type"),
        "entry_start": config.get("entry_start"),
        "entry_end": config.get("entry_end"),
        "force_exit": config.get("force_exit"),
        "candle_interval": config.get("candle_interval"),
    }

    rows = []
    keys = list(grid.keys())
    combos = itertools.product(*(grid[k] for k in keys))
    total = 0

    for values in combos:
        params = dict(base)
        params.update(dict(zip(keys, values)))

        active_count = sum(
            1
            for flag in ("use_breakout", "use_rsi", "use_ma")
            if params[flag]
        )
        if active_count == 0:
            continue
        if params["ma_fast"] >= params["ma_slow"]:
            continue

        total += 1
        result = run_backtest_engine(params)
        if result.get("error"):
            continue

        rows.append(
            {
                "total_pnl": result.get("total_pnl", 0.0),
                "final_capital": result.get("final_capital", 0.0),
                "max_drawdown": result.get("max_drawdown", 0.0),
                "win_rate": result.get("win_rate", 0.0),
                "total_trades": result.get("total_trades", 0),
                "sharpe": result.get("sharpe", 0.0),
                **params,
            }
        )

    rows.sort(
        key=lambda r: (
            r["total_pnl"],
            -abs(r["max_drawdown"]),
            r["win_rate"],
            r["sharpe"],
        ),
        reverse=True,
    )

    out = {
        "from_date": from_date,
        "to_date": to_date,
        "day_count": day_count,
        "evaluated_combinations": total,
        "successful_combinations": len(rows),
        "top_10": rows[:10],
    }
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
