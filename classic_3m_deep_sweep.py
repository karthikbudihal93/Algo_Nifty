"""
Classic 3-minute strategy sweep for collected NIFTY option archive data.

This script is intentionally standalone: it reads the stored 3m spot and option
CSV files, applies the bot's classic signal logic, and writes analysis artifacts.
"""
from __future__ import annotations

import itertools
import json
import math
import os
from collections import Counter, defaultdict
from datetime import datetime, timedelta

import numpy as np
import pandas as pd


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DHAN_DIR = os.path.join(DATA_DIR, "dhan")
OPTIONS_DIR = os.path.join(DHAN_DIR, "options")
SPOT_3M = os.path.join(DHAN_DIR, "nifty_spot_3m.csv")
CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
OUT_JSON = os.path.join(BASE_DIR, "classic_3m_deep_sweep_results.json")
OUT_MD = os.path.join(BASE_DIR, "classic_3m_deep_sweep_report.md")


def safe_float(value, default=None):
    try:
        if value is None or (isinstance(value, float) and math.isnan(value)):
            return default
        return float(value)
    except Exception:
        return default


def compute_rsi(prices, period=14):
    if len(prices) < period + 1:
        return 50.0
    deltas = np.diff(np.asarray(prices[-(period + 1):], dtype=float))
    gains = np.maximum(deltas, 0)
    losses = np.abs(np.minimum(deltas, 0))
    avg_gain = gains.mean()
    avg_loss = losses.mean()
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)


def compute_ema(prices, period):
    if len(prices) < period:
        return float(prices[-1])
    series = pd.Series(prices, dtype="float64")
    return round(float(series.ewm(span=period, adjust=False).mean().iloc[-1]), 2)


def get_atm_strike(price):
    return int(round(float(price) / 50) * 50)


def get_selected_strike(base_strike, option_type, strike_type):
    strike_type = str(strike_type or "ATM").upper()
    if strike_type == "1ITM":
        return base_strike - 50 if option_type == "CE" else base_strike + 50
    if strike_type == "1OTM":
        return base_strike + 50 if option_type == "CE" else base_strike - 50
    return base_strike


def compute_signal_from_history(prices, cfg):
    rsi_val = compute_rsi(prices, int(cfg["rsi_period"]))
    ema_fast = compute_ema(prices, int(cfg["ma_fast"]))
    ema_slow = compute_ema(prices, int(cfg["ma_slow"]))
    bo_bars = int(cfg["breakout_bars"])
    recent = prices[-bo_bars:] if len(prices) >= bo_bars else prices
    curr = prices[-1]
    bo_high = max(recent[:-1]) if len(recent) > 1 else recent[0]
    bo_low = min(recent[:-1]) if len(recent) > 1 else recent[0]

    rsi_sig = "bullish" if rsi_val < cfg["rsi_oversold"] else "bearish" if rsi_val > cfg["rsi_overbought"] else "neutral"
    ma_sig = "bullish" if ema_fast > ema_slow else "bearish" if ema_fast < ema_slow else "neutral"
    bo_sig = "bullish" if curr > bo_high else "bearish" if curr < bo_low else "neutral"

    active = []
    if cfg["use_rsi"]:
        active.append(rsi_sig)
    if cfg["use_ma"]:
        active.append(ma_sig)
    if cfg["use_breakout"]:
        active.append(bo_sig)

    if not active:
        return "neutral", {"rsi": rsi_sig, "ma": ma_sig, "breakout": bo_sig}

    bulls = active.count("bullish")
    bears = active.count("bearish")
    n = len(active)
    logic = cfg["signal_logic"]
    if logic == "AND":
        selected = "bullish" if bulls == n else "bearish" if bears == n else "neutral"
    elif logic == "OR":
        selected = "bullish" if bulls >= 1 else "bearish" if bears >= 1 else "neutral"
    else:
        threshold = 2 if n >= 3 else n
        selected = "bullish" if bulls >= threshold else "bearish" if bears >= threshold else "neutral"
    return selected, {"rsi": rsi_sig, "ma": ma_sig, "breakout": bo_sig}


def precompute_signals(spot, cfg):
    closes = spot["close"].astype(float)
    fast = closes.ewm(span=int(cfg["ma_fast"]), adjust=False).mean()
    slow = closes.ewm(span=int(cfg["ma_slow"]), adjust=False).mean()
    ma_sig = np.where(fast > slow, "bullish", np.where(fast < slow, "bearish", "neutral"))

    period = int(cfg["rsi_period"])
    delta = closes.diff()
    gains = delta.clip(lower=0).rolling(period).mean()
    losses = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gains / losses.replace(0, np.nan)
    rsi = (100 - (100 / (1 + rs))).fillna(50.0)
    rsi = np.where(losses.eq(0) & gains.gt(0), 100.0, rsi)
    rsi_sig = np.where(
        rsi < float(cfg["rsi_oversold"]),
        "bullish",
        np.where(rsi > float(cfg["rsi_overbought"]), "bearish", "neutral"),
    )

    bo_window = max(1, int(cfg["breakout_bars"]) - 1)
    bo_high = closes.rolling(bo_window, min_periods=1).max().shift(1)
    bo_low = closes.rolling(bo_window, min_periods=1).min().shift(1)
    bo_sig = np.where(closes > bo_high, "bullish", np.where(closes < bo_low, "bearish", "neutral"))

    selected = []
    components = []
    logic = cfg["signal_logic"]
    for idx in range(len(spot)):
        active = []
        if cfg["use_rsi"]:
            active.append(rsi_sig[idx])
        if cfg["use_ma"]:
            active.append(ma_sig[idx])
        if cfg["use_breakout"]:
            active.append(bo_sig[idx])
        if not active:
            sig = "neutral"
        else:
            bulls = active.count("bullish")
            bears = active.count("bearish")
            n = len(active)
            if logic == "AND":
                sig = "bullish" if bulls == n else "bearish" if bears == n else "neutral"
            elif logic == "OR":
                sig = "bullish" if bulls >= 1 else "bearish" if bears >= 1 else "neutral"
            else:
                threshold = 2 if n >= 3 else n
                sig = "bullish" if bulls >= threshold else "bearish" if bears >= threshold else "neutral"
        selected.append(sig)
        components.append({"rsi": str(rsi_sig[idx]), "ma": str(ma_sig[idx]), "breakout": str(bo_sig[idx])})
    return selected, components


def load_spot():
    df = pd.read_csv(SPOT_3M)
    df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
    df = df.dropna(subset=["timestamp"]).sort_values("timestamp").drop_duplicates("timestamp")
    return df.reset_index(drop=True)


def load_option_chains():
    chains = defaultdict(dict)
    rows = []
    for name in os.listdir(OPTIONS_DIR):
        if not name.endswith("_3m.csv"):
            continue
        parts = name[:-4].split("_")
        if len(parts) < 7:
            continue
        security_id, _, month_year, strike, option_type, expiry = parts[:6]
        path = os.path.join(OPTIONS_DIR, name)
        df = pd.read_csv(path)
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
        df = df.dropna(subset=["timestamp"]).sort_values("timestamp").drop_duplicates("timestamp")
        if df.empty:
            continue
        df = df.set_index("timestamp")
        strike_i = int(strike)
        expiry_date = pd.to_datetime(expiry, format="%Y%m%d").date()
        key = (expiry_date, strike_i, option_type)
        chains[key] = {
            "security_id": security_id,
            "month_year": month_year,
            "path": path,
            "frame": df,
            "first_ts": df.index.min(),
            "last_ts": df.index.max(),
        }
        rows.append({"expiry": expiry_date.isoformat(), "strike": strike_i, "option_type": option_type, "rows": len(df)})
    return chains, rows


def nearest_expiry(chains, trade_date):
    expiries = sorted({key[0] for key in chains if key[0] >= trade_date})
    return expiries[0] if expiries else None


def option_row(chain_entry, timestamp):
    frame = chain_entry["frame"]
    lookup = chain_entry.setdefault("lookup", {})
    if not lookup:
        lookup.update({ts: row for ts, row in frame.iterrows()})
    row = lookup.get(timestamp)
    if row is not None:
        return row
    idx = frame.index.get_indexer([timestamp], method="nearest", tolerance=pd.Timedelta(minutes=1))[0]
    if idx < 0:
        return None
    return frame.iloc[idx]


def calculate_position_size(capital, premium, lot_size, brokerage=20):
    per_lot = premium * lot_size + brokerage
    lots = int(capital // per_lot)
    return lots, lots * lot_size


def backtest(spot, chains, cfg):
    equity = float(cfg["capital"])
    capital = float(cfg["capital"])
    brokerage = float(cfg["brokerage"])
    lot_size = int(cfg["lot_size"])
    entry_start = datetime.strptime(cfg["entry_start"], "%H:%M").time()
    entry_end = datetime.strptime(cfg["entry_end"], "%H:%M").time()
    force_exit = datetime.strptime(cfg["force_exit"], "%H:%M").time()
    warmup = max(int(cfg["ma_slow"]), int(cfg["breakout_bars"]), int(cfg["rsi_period"])) + 1
    max_daily_loss_pct = float(cfg["max_daily_loss_pct"])
    max_daily_loss_amount = cfg["capital"] * max_daily_loss_pct / 100.0

    trades = []
    equity_curve = [round(equity, 2)]
    position = None
    daily_pnl = defaultdict(float)
    signal_counter = Counter()
    component_counter = Counter()
    selected_signals, selected_components = precompute_signals(spot, cfg)

    for idx in range(len(spot) - 1):
        bar = spot.iloc[idx]
        next_bar = spot.iloc[idx + 1]
        bar_ts = bar["timestamp"]
        next_ts = next_bar["timestamp"]

        if position is not None:
            row = option_row(position["chain"], bar_ts)
            if row is not None:
                curr_price = round(safe_float(row.get("close"), position["entry_price"]), 2)
                position["peak_price"] = max(position["peak_price"], curr_price)
                stop_price = position["entry_price"] * (1 - cfg["sl_pct"] / 100.0)
                target_price = position["entry_price"] * (1 + cfg["tp_pct"] / 100.0)
                trail_price = None
                if cfg["trailing_sl_pct"] > 0 and position["peak_price"] > position["entry_price"]:
                    trail_price = position["peak_price"] * (1 - cfg["trailing_sl_pct"] / 100.0)

                exit_reason = None
                if curr_price <= stop_price:
                    exit_reason = "SL"
                elif curr_price >= target_price:
                    exit_reason = "TP"
                elif trail_price is not None and curr_price <= trail_price:
                    exit_reason = "TSL"
                elif bar_ts.time() >= force_exit:
                    exit_reason = "Force"
                elif idx == len(spot) - 2:
                    exit_reason = "End"

                if exit_reason:
                    pnl = round((curr_price - position["entry_price"]) * position["qty"] - brokerage * 2, 2)
                    equity = round(equity + pnl, 2)
                    daily_pnl[bar_ts.date()] += pnl
                    equity_curve.append(equity)
                    trades.append({
                        "entry_time": position["entry_time"].strftime("%Y-%m-%d %H:%M:%S"),
                        "exit_time": bar_ts.strftime("%Y-%m-%d %H:%M:%S"),
                        "option_type": position["option_type"],
                        "strike": position["strike"],
                        "entry": position["entry_price"],
                        "exit": curr_price,
                        "qty": position["qty"],
                        "pnl": pnl,
                        "reason": exit_reason,
                        "signal": position["signal"],
                        "components": position["components"],
                    })
                    position = None

        if position is not None or idx + 1 < warmup:
            continue

        signal = selected_signals[idx]
        components = selected_components[idx]
        signal_counter[signal] += 1
        for name, value in components.items():
            component_counter[f"{name}:{value}"] += 1
        if signal not in ("bullish", "bearish"):
            continue
        trade_date = next_ts.date()
        if next_ts.time() < entry_start or next_ts.time() >= entry_end:
            continue
        if daily_pnl[trade_date] <= -max_daily_loss_amount:
            continue

        option_type = "CE" if signal == "bullish" else "PE"
        base_strike = get_atm_strike(float(next_bar["open"]))
        strike = get_selected_strike(base_strike, option_type, cfg["strike_type"])
        expiry = nearest_expiry(chains, trade_date)
        if expiry is None:
            continue
        chain = chains.get((expiry, strike, option_type))
        if chain is None:
            continue
        row = option_row(chain, next_ts)
        if row is None:
            continue
        entry_price = safe_float(row.get("open"))
        if entry_price is None or entry_price <= 0:
            continue
        lots, qty = calculate_position_size(equity, entry_price, lot_size, brokerage)
        if lots <= 0:
            continue

        position = {
            "chain": chain,
            "option_type": option_type,
            "strike": strike,
            "entry_price": round(entry_price, 2),
            "entry_time": next_ts,
            "qty": qty,
            "lots": lots,
            "peak_price": round(entry_price, 2),
            "signal": signal,
            "components": components,
        }

    pnls = [t["pnl"] for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    peak = capital
    max_dd = 0.0
    for value in equity_curve:
        peak = max(peak, value)
        max_dd = min(max_dd, (value - peak) / peak * 100)
    ret = {
        "error": None if trades else "No trades",
        "total_pnl": round(equity - capital, 2),
        "final_capital": round(equity, 2),
        "return_pct": round((equity - capital) / capital * 100, 2),
        "total_trades": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / len(trades) * 100, 1) if trades else 0.0,
        "avg_pnl": round(np.mean(pnls), 2) if pnls else 0.0,
        "avg_win": round(np.mean(wins), 2) if wins else 0.0,
        "avg_loss": round(np.mean(losses), 2) if losses else 0.0,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss else (999.0 if gross_win else 0.0),
        "max_drawdown_pct": round(max_dd, 2),
        "max_drawdown_rupees": round(min(np.asarray(equity_curve) - np.maximum.accumulate(equity_curve)), 2) if equity_curve else 0.0,
        "exit_reasons": dict(Counter(t["reason"] for t in trades)),
        "signal_counts": dict(signal_counter),
        "component_counts": dict(component_counter),
        "trades_sample": trades[:5],
    }
    ret.update({k: cfg[k] for k in [
        "capital", "strategy_mode", "candle_interval", "strike_type", "ma_fast", "ma_slow",
        "rsi_period", "rsi_overbought", "rsi_oversold", "breakout_bars", "signal_logic",
        "use_breakout", "use_rsi", "use_ma", "sl_pct", "tp_pct", "trailing_sl_pct",
        "max_daily_loss_pct",
    ]})
    return ret


def summarize_group(results, key):
    rows = []
    for value in sorted({r[key] for r in results}, key=lambda x: str(x)):
        group = [r for r in results if r[key] == value and not r.get("error")]
        if not group:
            continue
        rows.append({
            key: value,
            "runs": len(group),
            "avg_pnl": round(float(np.mean([r["total_pnl"] for r in group])), 2),
            "median_pnl": round(float(np.median([r["total_pnl"] for r in group])), 2),
            "avg_win_rate": round(float(np.mean([r["win_rate"] for r in group])), 1),
            "avg_pf": round(float(np.mean([r["profit_factor"] for r in group])), 2),
            "best_pnl": max(r["total_pnl"] for r in group),
        })
    return sorted(rows, key=lambda r: r["avg_pnl"], reverse=True)


def write_report(payload):
    top = payload["top_results"][:15]
    lines = [
        "# Classic 3m Deep Sweep Report",
        "",
        f"Generated: {payload['generated_at']}",
        f"Capital: Rs. {payload['capital']:,}",
        f"Spot rows: {payload['data']['spot_rows']} ({payload['data']['spot_from']} to {payload['data']['spot_to']})",
        f"3m option contracts: {payload['data']['option_contracts']}",
        f"Completed combinations: {payload['completed']} / {payload['planned']}",
        "",
        "## Top 15 by Total PnL",
        "",
        "| Rank | PnL | Final | Trades | WR | PF | DD% | Logic | Signals | MA | RSI | BO | Risk | Strike |",
        "|---:|---:|---:|---:|---:|---:|---:|---|---|---|---|---|---|---|",
    ]
    for idx, r in enumerate(top, 1):
        signals = "".join([
            "M" if r["use_ma"] else "-",
            "B" if r["use_breakout"] else "-",
            "R" if r["use_rsi"] else "-",
        ])
        risk = f"{r['sl_pct']}/{r['tp_pct']}/{r['trailing_sl_pct']}"
        rsi = f"{r['rsi_oversold']}/{r['rsi_overbought']}"
        ma = f"{r['ma_fast']}/{r['ma_slow']}"
        lines.append(
            f"| {idx} | {r['total_pnl']:.0f} | {r['final_capital']:.0f} | {r['total_trades']} | "
            f"{r['win_rate']:.1f}% | {r['profit_factor']:.2f} | {r['max_drawdown_pct']:.2f} | "
            f"{r['signal_logic']} | {signals} | {ma} | {rsi} | {r['breakout_bars']} | {risk} | {r['strike_type']} |"
        )
    lines.extend([
        "",
        "## Factor Averages",
        "",
    ])
    for title, key in [
        ("Signal Logic", "signal_logic"),
        ("Strike Type", "strike_type"),
        ("MA Fast", "ma_fast"),
        ("MA Slow", "ma_slow"),
        ("Breakout Bars", "breakout_bars"),
        ("RSI Oversold", "rsi_oversold"),
        ("RSI Overbought", "rsi_overbought"),
        ("SL %", "sl_pct"),
        ("TP %", "tp_pct"),
        ("Trailing SL %", "trailing_sl_pct"),
        ("Max Daily Loss %", "max_daily_loss_pct"),
    ]:
        lines.append(f"### {title}")
        lines.append("")
        lines.append(f"| {key} | Runs | Avg PnL | Median PnL | Avg WR | Avg PF | Best PnL |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|")
        for row in payload["factor_summary"][key][:10]:
            lines.append(
                f"| {row[key]} | {row['runs']} | {row['avg_pnl']:.0f} | {row['median_pnl']:.0f} | "
                f"{row['avg_win_rate']:.1f}% | {row['avg_pf']:.2f} | {row['best_pnl']:.0f} |"
            )
        lines.append("")
    with open(OUT_MD, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main():
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        base_config = json.load(f)
    spot = load_spot()
    chains, chain_rows = load_option_chains()
    if spot.empty:
        raise SystemExit("No 3m spot data found.")
    if not chains:
        raise SystemExit("No 3m option archive files found.")

    first_trade_date = min(meta["first_ts"].date() for meta in chains.values())
    last_trade_date = max(meta["last_ts"].date() for meta in chains.values())
    spot = spot[(spot["timestamp"].dt.date >= first_trade_date - timedelta(days=10)) & (spot["timestamp"].dt.date <= last_trade_date)]
    spot = spot.reset_index(drop=True)

    base = {
        "capital": 100000,
        "brokerage": 20,
        "strategy_mode": "classic",
        "candle_interval": 3,
        "lot_size": int(base_config.get("lot_size", 65) or 65),
        "entry_start": base_config.get("entry_start", "09:30"),
        "entry_end": base_config.get("entry_end", "15:30"),
        "force_exit": base_config.get("force_exit", "15:15"),
        "rsi_period": 14,
    }

    signal_sets = [
        {"use_ma": True, "use_breakout": False, "use_rsi": False},
        {"use_ma": False, "use_breakout": True, "use_rsi": False},
        {"use_ma": False, "use_breakout": False, "use_rsi": True},
        {"use_ma": True, "use_breakout": True, "use_rsi": False},
        {"use_ma": True, "use_breakout": False, "use_rsi": True},
        {"use_ma": False, "use_breakout": True, "use_rsi": True},
        {"use_ma": True, "use_breakout": True, "use_rsi": True},
    ]
    grid = {
        "strike_type": ["ATM", "1ITM"],
        "ma_fast": [5, 9],
        "ma_slow": [20, 39],
        "breakout_bars": [20, 30],
        "rsi_oversold": [35, 40],
        "rsi_overbought": [60, 65],
        "signal_logic": ["AND", "2of3", "OR"],
        "sl_pct": [8.0, 12.0],
        "tp_pct": [18.0, 24.0, 35.0],
        "trailing_sl_pct": [0.0, 1.0],
        "max_daily_loss_pct": [25.0],
    }

    configs = []
    for sig in signal_sets:
        active_grid = dict(grid)
        if not sig["use_rsi"]:
            active_grid["rsi_oversold"] = [35]
            active_grid["rsi_overbought"] = [65]
        if not sig["use_breakout"]:
            active_grid["breakout_bars"] = [30]
        if not sig["use_ma"]:
            active_grid["ma_fast"] = [5]
            active_grid["ma_slow"] = [20]
        if sum(1 for enabled in sig.values() if enabled) < 2:
            active_grid["signal_logic"] = ["AND"]
        for values in itertools.product(*active_grid.values()):
            cfg = dict(base)
            cfg.update(dict(zip(active_grid.keys(), values)))
            cfg.update(sig)
            if cfg["ma_fast"] >= cfg["ma_slow"]:
                continue
            configs.append(tuple(sorted(cfg.items())))
    unique_configs = [dict(items) for items in sorted(set(configs))]

    results = []
    planned = len(unique_configs)
    print(f"Running {planned} classic 3m combinations on {len(spot)} spot rows and {len(chains)} option contracts...", flush=True)
    for idx, cfg in enumerate(unique_configs, 1):
        result = backtest(spot, chains, cfg)
        results.append(result)
        if idx % 100 == 0 or idx == planned:
            best = max((r for r in results if not r.get("error")), key=lambda r: r["total_pnl"], default=None)
            best_text = f" best Rs.{best['total_pnl']:.0f}" if best else ""
            print(f"  {idx}/{planned}{best_text}", flush=True)

    valid = [r for r in results if not r.get("error")]
    top = sorted(valid, key=lambda r: (r["total_pnl"], r["profit_factor"], -abs(r["max_drawdown_pct"])), reverse=True)
    factor_keys = [
        "signal_logic", "strike_type", "ma_fast", "ma_slow", "breakout_bars",
        "rsi_oversold", "rsi_overbought", "sl_pct", "tp_pct", "trailing_sl_pct",
        "max_daily_loss_pct", "use_ma", "use_breakout", "use_rsi",
    ]
    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "capital": 100000,
        "planned": planned,
        "completed": len(results),
        "valid_results": len(valid),
        "data": {
            "spot_rows": len(spot),
            "spot_from": spot["timestamp"].min().strftime("%Y-%m-%d %H:%M:%S"),
            "spot_to": spot["timestamp"].max().strftime("%Y-%m-%d %H:%M:%S"),
            "option_contracts": len(chains),
            "option_rows_by_expiry": chain_rows,
        },
        "top_results": top[:100],
        "factor_summary": {key: summarize_group(valid, key) for key in factor_keys},
        "all_results": results,
    }
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, default=str)
    write_report(payload)
    print(f"Saved JSON: {OUT_JSON}", flush=True)
    print(f"Saved report: {OUT_MD}", flush=True)


if __name__ == "__main__":
    main()
