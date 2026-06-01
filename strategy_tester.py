"""
Standalone Strategy Backtester for Nifty Options
- Reads data from nifty_options_bot/data/ directory
- Does NOT modify any existing bot code
- Tests multiple strategies and parameter combos on actual options data
"""
import pandas as pd
import numpy as np
import os
import glob
from datetime import datetime

# ── Paths ──
BASE = os.path.join(os.path.expanduser("~"), "Downloads", "nifty_options_bot")
OPTS_DIR = os.path.join(BASE, "data", "dhan", "options")
SPOT_5M  = os.path.join(BASE, "data", "nifty_spot_5m.csv")
SPOT_3M  = os.path.join(BASE, "data", "nifty_spot_3m.csv")
DAILY    = os.path.join(BASE, "data", "nifty_50_daily.csv")
LOG_FILE = os.path.join(BASE, "strategy_test_results.json")

# ── Helpers ──
def ema(prices, period):
    if len(prices) < period:
        return prices[-1] if prices else 0
    k = 2.0 / (period + 1)
    e = sum(prices[:period]) / period
    for p in prices[period:]:
        e = p * k + e * (1 - k)
    return round(e, 2)

def ema_series(prices, period):
    if not prices:
        return []
    series = []
    k = 2.0 / (period + 1)
    e = None
    for i, p in enumerate(prices):
        if i + 1 < period:
            series.append(None)
            continue
        if i + 1 == period:
            e = sum(prices[:period]) / period
        else:
            e = p * k + e * (1 - k)
        series.append(round(e, 2))
    return series

def rsi(prices, period=14):
    if len(prices) < period + 1:
        return 50.0
    deltas = [prices[i] - prices[i-1] for i in range(1, len(prices))]
    gains  = [max(d, 0) for d in deltas[-period:]]
    losses = [abs(min(d, 0)) for d in deltas[-period:]]
    ag = sum(gains) / period
    al = sum(losses) / period
    if al == 0:
        return 100.0
    rs = ag / al
    return round(100 - 100 / (1 + rs), 2)

def atm_strike(price):
    return round(price / 50) * 50

def get_time(ts):
    """Extract time from timestamp"""
    if hasattr(ts, 'time'):
        return ts.time()
    s = str(ts)[:19]
    return datetime.strptime(s, '%Y-%m-%d %H:%M:%S').time()

# ── Load data ──
print("Loading data...")

spot = pd.read_csv(SPOT_5M)
spot['timestamp'] = pd.to_datetime(spot['timestamp'], errors='coerce')
spot = spot.dropna(subset=['timestamp']).sort_values('timestamp').drop_duplicates('timestamp').reset_index(drop=True)
print("  Spot 5m: {} rows, {} to {}".format(len(spot), spot['timestamp'].iloc[0], spot['timestamp'].iloc[-1]))

daily = pd.read_csv(DAILY)
daily['Date'] = pd.to_datetime(daily['Date'])
daily = daily.sort_values('Date').reset_index(drop=True)
print("  Daily:  {} rows".format(len(daily)))

# Load option chain files
all_opt_files = sorted(glob.glob(os.path.join(OPTS_DIR, "*.csv")))
expiry_groups = {}
for f in all_opt_files:
    parts = os.path.basename(f).replace('.csv', '').split('_')
    exp = parts[-2]
    if exp not in expiry_groups:
        expiry_groups[exp] = []
    expiry_groups[exp].append(f)

print("  Option expiries:")
for exp in sorted(expiry_groups):
    n5 = len([f for f in expiry_groups[exp] if '_5m.csv' in f])
    n3 = len([f for f in expiry_groups[exp] if '_3m.csv' in f])
    print("    {}: {} (5m), {} (3m)".format(exp, n5, n3))

def load_chain(expiry, interval='5m'):
    files = [f for f in expiry_groups.get(expiry, []) if '_{}.csv'.format(interval) in f]
    chain = {}
    for f in files:
        parts = os.path.basename(f).replace('.csv', '').split('_')
        otype = parts[-3]
        strike = int(parts[-4])
        df = pd.read_csv(f)
        df['timestamp'] = pd.to_datetime(df['timestamp'], errors='coerce')
        df = df.dropna(subset=['timestamp']).sort_values('timestamp').drop_duplicates('timestamp').reset_index(drop=True)
        chain[(strike, otype)] = df
    return chain

# ── Backtest engine ──
def run_backtest(spot_df, chain, strategy, sl_pct, tp_pct, entry_start="09:35", entry_end="14:55"):
    """
    Generic backtest runner.
    strategy: function(spot_df, chain, i, position, sl_pct, tp_pct) -> action
    Returns list of completed trades
    """
    closes = spot_df['close'].tolist()
    highs  = spot_df['high'].tolist()
    lows   = spot_df['low'].tolist()
    vols   = spot_df['volume'].tolist() if 'volume' in spot_df.columns else [0] * len(closes)
    times  = spot_df['timestamp'].tolist()

    t_start = datetime.strptime(entry_start, '%H:%M').time()
    t_end   = datetime.strptime(entry_end,   '%H:%M').time()

    trades = []
    pos = None  # dict with keys: type, strike, entry_price, qty, peak_price

    for i in range(50, len(closes)):
        ct = get_time(times[i])
        if ct < t_start or ct > t_end:
            continue

        # ── Manage open position ──
        if pos is not None:
            key = (pos['strike'], pos['type'])
            if key in chain:
                od = chain[key]
                mask = od['timestamp'] <= times[i]
                if mask.any():
                    cp = float(od.loc[mask, 'close'].iloc[-1])
                    pos['peak_price'] = max(pos['peak_price'], cp)
                    pct = (cp - pos['entry_price']) / pos['entry_price'] * 100

                    exited = False
                    reason = None
                    if pct <= -sl_pct:
                        exited = True
                        reason = 'SL'
                    elif pct >= tp_pct:
                        exited = True
                        reason = 'TP'

                    if exited:
                        pnl = round((cp - pos['entry_price']) * pos['qty'] - 40, 2)
                        trades.append({
                            'entry_time': str(pos['entry_time']),
                            'exit_time': str(times[i]),
                            'type': pos['type'],
                            'strike': pos['strike'],
                            'entry_price': pos['entry_price'],
                            'exit_price': cp,
                            'qty': pos['qty'],
                            'pnl': pnl,
                            'pnl_pct': round(pct, 2),
                            'reason': reason
                        })
                        pos = None

        if pos is not None:
            continue

        # ── Look for new entry ──
        sig = strategy(closes, highs, lows, vols, times, i)

        if sig == 'BUY':
            strike = atm_strike(closes[i])
            key = (strike, 'CE')
            if key in chain:
                od = chain[key]
                mask = od['timestamp'] <= times[i]
                if mask.any():
                    ep = float(od.loc[mask, 'close'].iloc[-1])
                    qty = max(1, int(20000 / (ep * 65))) * 65
                    pos = {'type': 'CE', 'strike': strike, 'entry_price': ep, 'qty': qty,
                           'entry_time': times[i], 'peak_price': ep}

        elif sig == 'SELL':
            strike = atm_strike(closes[i])
            key = (strike, 'PE')
            if key in chain:
                od = chain[key]
                mask = od['timestamp'] <= times[i]
                if mask.any():
                    ep = float(od.loc[mask, 'close'].iloc[-1])
                    qty = max(1, int(20000 / (ep * 65))) * 65
                    pos = {'type': 'PE', 'strike': strike, 'entry_price': ep, 'qty': qty,
                           'entry_time': times[i], 'peak_price': ep}

    return trades

# ── Strategy definitions ──
def strat_ema_crossover(closes, highs, lows, vols, times, i):
    """EMA 5/39 crossover"""
    fast_cur  = ema(closes[:i+1], 5)
    slow_cur  = ema(closes[:i+1], 39)
    fast_prev = ema(closes[:i], 5)
    slow_prev = ema(closes[:i], 39)
    if fast_prev <= slow_prev and fast_cur > slow_cur:
        return 'BUY'
    if fast_prev >= slow_prev and fast_cur < slow_cur:
        return 'SELL'
    return None

def strat_ema_pullback(closes, highs, lows, vols, times, i):
    """EMA 5/39 crossover + pullback touch on slow EMA"""
    if i < 42:
        return None
    fs = ema_series(closes[:i+1], 5)
    ss = ema_series(closes[:i+1], 39)
    if fs[-1] is None or ss[-1] is None or fs[-2] is None or ss[-2] is None:
        return None
    cross_up   = fs[-2] <= ss[-2] and fs[-1] > ss[-1]
    cross_down = fs[-2] >= ss[-2] and fs[-1] < ss[-1]
    if cross_up:
        return 'BUY'
    if cross_down:
        return 'SELL'
    return None

def strat_rsi_ema(closes, highs, lows, vols, times, i):
    """RSI oversold/overbought + EMA trend filter"""
    r = rsi(closes[:i+1], 14)
    ef = ema(closes[:i+1], 5)
    es = ema(closes[:i+1], 21)
    if r < 35 and ef > es:
        return 'BUY'
    if r > 65 and ef < es:
        return 'SELL'
    return None

def strat_breakout(closes, highs, lows, vols, times, i):
    """Price breakout above/below 20-bar range"""
    if i < 22:
        return None
    hh = max(highs[i-20:i])
    ll = min(lows[i-20:i])
    if closes[i] > hh:
        return 'BUY'
    if closes[i] < ll:
        return 'SELL'
    return None

def strat_vwap_mean_reversion(closes, highs, lows, vols, times, i):
    """Buy dips to VWAP in uptrend, sell rallies in downtrend"""
    if i < 20:
        return None
    start = max(0, i - 200)
    tp = [(highs[j] + lows[j] + closes[j]) / 3.0 for j in range(start, i+1)]
    vwap = np.mean(tp)
    e21 = ema(closes[:i+1], 21)
    if closes[i] <= vwap * 1.003 and closes[i] > e21:
        return 'BUY'
    if closes[i] >= vwap * 0.997 and closes[i] < e21:
        return 'SELL'
    return None

def strat_ema_9_21(closes, highs, lows, vols, times, i):
    """Faster EMA 9/21 crossover"""
    fast_cur  = ema(closes[:i+1], 9)
    slow_cur  = ema(closes[:i+1], 21)
    fast_prev = ema(closes[:i], 9)
    slow_prev = ema(closes[:i], 21)
    if fast_prev <= slow_prev and fast_cur > slow_cur:
        return 'BUY'
    if fast_prev >= slow_prev and fast_cur < slow_cur:
        return 'SELL'
    return None

def strat_rsi_divergence(closes, highs, lows, vols, times, i):
    """RSI divergence: RSI crossing 40 from below = buy, 60 from above = sell"""
    r_cur  = rsi(closes[:i+1], 14)
    r_prev = rsi(closes[:i], 14)
    if r_prev < 40 and r_cur >= 40:
        return 'BUY'
    if r_prev > 60 and r_cur <= 60:
        return 'SELL'
    return None

def strat_supertrend(closes, highs, lows, vols, times, i):
    """Simple supertrend using ATR"""
    if i < 14:
        return None
    atr_vals = []
    for j in range(max(1, i-14), i+1):
        tr = max(highs[j] - lows[j], abs(highs[j] - closes[j-1]), abs(lows[j] - closes[j-1]))
        atr_vals.append(tr)
    atr = np.mean(atr_vals)
    mid = (highs[i] + lows[i]) / 2.0
    upper = mid + 2 * atr
    lower = mid - 2 * atr
    if closes[i] > upper:
        return 'BUY'
    if closes[i] < lower:
        return 'SELL'
    return None

# ── Analyze trades ──
def analyze(trades, label):
    if not trades:
        return None
    df = pd.DataFrame(trades)
    total = df['pnl'].sum()
    wins  = df[df['pnl'] > 0]
    losses = df[df['pnl'] <= 0]
    wr    = len(wins) / len(df) * 100
    aw    = wins['pnl'].mean()   if len(wins)  > 0 else 0
    al    = losses['pnl'].mean() if len(losses) > 0 else 0
    pf    = abs(wins['pnl'].sum() / losses['pnl'].sum()) if losses['pnl'].sum() != 0 else 999
    cum   = df['pnl'].cumsum()
    mdd   = (cum - cum.cummax()).min()

    # consecutive
    fl = (df['pnl'] > 0).astype(int)
    mcw, mcl, cw, cl = 0, 0, 0, 0
    for f in fl:
        if f:
            cw += 1; cl = 0; mcw = max(mcw, cw)
        else:
            cl += 1; cw = 0; mcl = max(mcl, cl)

    return {
        'label': label, 'trades': len(df), 'pnl': round(total, 2),
        'win_rate': round(wr, 1), 'avg_win': round(aw, 2), 'avg_loss': round(al, 2),
        'pf': round(pf, 2), 'max_dd': round(mdd, 2),
        'wins': len(wins), 'losses': len(losses),
        'max_consec_wins': mcw, 'max_consec_losses': mcl
    }

# ── Run all backtests ──
print("\n========================================")
print("  RUNNING BACKTESTS")
print("========================================\n")

STRATEGIES = [
    ('EMA_5_39',          strat_ema_crossover),
    ('EMA_5_39_Pullback', strat_ema_pullback),
    ('EMA_9_21',          strat_ema_9_21),
    ('RSI_EMA',           strat_rsi_ema),
    ('RSI_Divergence',    strat_rsi_divergence),
    ('Breakout_20',       strat_breakout),
    ('VWAP_Reversion',    strat_vwap_mean_reversion),
    ('Supertrend',        strat_supertrend),
]

SL_TP = [(5, 25), (7, 35), (8, 40), (10, 30), (10, 50), (12, 50), (15, 60)]

all_results = []

for expiry in sorted(expiry_groups.keys()):
    chain = load_chain(expiry, '5m')
    if not chain:
        continue

    # Get date range
    ts_all = []
    for k, v in chain.items():
        ts_all.extend(v['timestamp'].tolist())
    if not ts_all:
        continue
    lo, hi = min(ts_all), max(ts_all)

    spot_sub = spot[(spot['timestamp'] >= lo) & (spot['timestamp'] <= hi)].reset_index(drop=True)
    if spot_sub.empty:
        continue

    print("Expiry {}: {} contracts, {} spot rows".format(expiry, len(chain), len(spot_sub)))

    for strat_name, strat_fn in STRATEGIES:
        for sl, tp in SL_TP:
            trades = run_backtest(spot_sub, chain, strat_fn, sl, tp)
            r = analyze(trades, "{} SL={}% TP={}%".format(strat_name, sl, tp))
            if r:
                r['strategy'] = strat_name
                r['sl'] = sl; r['tp'] = tp
                r['expiry'] = expiry
                all_results.append(r)

# ── Print results ──
if not all_results:
    print("\nNo trades generated by any strategy!")
else:
    rdf = pd.DataFrame(all_results).sort_values('pnl', ascending=False)

    print("\n\n========================================")
    print("  TOP 20 CONFIGURATIONS BY PNL")
    print("========================================")
    print()
    h = "{:<28} {:<10} {:<8} {:<10} {:<10} {:<10} {:<12} {:<8}"
    print(h.format("Strategy", "Expiry", "SL/TP", "PnL", "WinRate", "PF", "MaxDD", "Trades"))
    print("-" * 100)
    for _, row in rdf.head(20).iterrows():
        print("{:<28} {:<10} {:<8} Rs.{:<8} {:<10} {:<10} Rs.{:<8} {:<8}".format(
            row['strategy'][:28], str(row['expiry'])[:10],
            "{}/{}".format(row['sl'], row['tp']),
            str(int(row['pnl']))[:8],
            "{}%".format(row['win_rate']),
            str(row['pf'])[:10],
            str(int(row['max_dd']))[:8],
            str(row['trades'])[:8]))

    # Best per strategy
    print("\n\n========================================")
    print("  BEST CONFIG PER STRATEGY")
    print("========================================")
    for s in rdf['strategy'].unique():
        m = rdf[rdf['strategy'] == s]
        best = m.loc[m['pnl'].idxmax()]
        print("\n  {}:".format(s))
        print("    Best:  SL={}%, TP={}% | Expiry: {}".format(best['sl'], best['tp'], best['expiry']))
        print("    PnL: Rs. {} | WR: {}% | PF: {} | MaxDD: Rs. {} | Trades: {}".format(
            best['pnl'], best['win_rate'], best['pf'], best['max_dd'], best['trades']))
        print("    Wins: {} | Losses: {} | MaxConsecW: {} | MaxConsecL: {}".format(
            best['wins'], best['losses'], best['max_consec_wins'], best['max_consec_losses']))

    # Average per strategy
    print("\n\n========================================")
    print("  AVERAGE PER STRATEGY (all expiries)")
    print("========================================")
    for s in rdf['strategy'].unique():
        m = rdf[rdf['strategy'] == s]
        print("  {:<25} Avg PnL: Rs. {:<10} Avg WR: {}%  Avg PF: {}  Avg MaxDD: Rs. {}  ({} configs)".format(
            s, round(m['pnl'].mean(), 2), round(m['win_rate'].mean(), 1),
            round(m['pf'].mean(), 2), round(m['max_dd'].mean(), 2), len(m)))

    # Best SL/TP
    print("\n\n========================================")
    print("  BEST SL/TP COMBO (averaged)")
    print("========================================")
    for (sl, tp), g in rdf.groupby(['sl', 'tp']):
        print("  SL={:>2}% TP={:>2}%  =>  Avg PnL: Rs. {:<10} Avg WR: {}%  Avg PF: {}  ({} runs)".format(
            sl, tp, round(g['pnl'].mean(), 2), round(g['win_rate'].mean(), 1),
            round(g['pf'].mean(), 2), len(g)))

    # Save results
    rdf.to_json(LOG_FILE, orient='records', indent=2)
    print("\n\nResults saved to: {}".format(LOG_FILE))

print("\n=== DONE ===")
