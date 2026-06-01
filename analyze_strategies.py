"""
Comprehensive strategy backtest analysis for Nifty Options Bot.
Tests multiple strategies on actual options data and reports results.
"""
import pandas as pd
import numpy as np
import os, json, glob
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
OPTS_DIR = os.path.join(BASE_DIR, 'data', 'dhan', 'options')

# ── Load all option files ──
all_files = sorted(glob.glob(os.path.join(OPTS_DIR, '*.csv')))
expiry_groups = {}
for f in all_files:
    parts = os.path.basename(f).replace('.csv','').split('_')
    expiry = parts[-2]
    if expiry not in expiry_groups:
        expiry_groups[expiry] = []
    expiry_groups[expiry].append(f)

# Load spot data
spot_5m = pd.read_csv(os.path.join(BASE_DIR, 'data', 'nifty_spot_5m.csv'))
spot_5m['timestamp'] = pd.to_datetime(spot_5m['timestamp'], errors='coerce')
spot_5m = spot_5m.dropna(subset=['timestamp']).sort_values('timestamp').reset_index(drop=True)

spot_3m = pd.read_csv(os.path.join(BASE_DIR, 'data', 'nifty_spot_3m.csv'))
spot_3m['timestamp'] = pd.to_datetime(spot_3m['timestamp'], errors='coerce')
spot_3m = spot_3m.dropna(subset=['timestamp']).sort_values('timestamp').reset_index(drop=True)

daily = pd.read_csv(os.path.join(BASE_DIR, 'data', 'nifty_50_daily.csv'))
daily['Date'] = pd.to_datetime(daily['Date'])
daily = daily.sort_values('Date').reset_index(drop=True)

print("=== DATA LOADED ===")
print("Spot 5m: {} rows, {} to {}".format(len(spot_5m), spot_5m['timestamp'].iloc[0], spot_5m['timestamp'].iloc[-1]))
print("Spot 3m: {} rows, {} to {}".format(len(spot_3m), spot_3m['timestamp'].iloc[0], spot_3m['timestamp'].iloc[-1]))
print("Daily:   {} rows, {} to {}".format(len(daily), daily['Date'].iloc[0].date(), daily['Date'].iloc[-1].date()))

for exp in sorted(expiry_groups.keys()):
    n_5m = len([f for f in expiry_groups[exp] if '_5m.csv' in f])
    n_3m = len([f for f in expiry_groups[exp] if '_3m.csv' in f])
    print("Expiry {}: {} (5m), {} (3m)".format(exp, n_5m, n_3m))

# ── Helper functions ──
def compute_ema(prices, period):
    if len(prices) < period:
        return prices[-1] if prices else 0
    k = 2.0 / (period + 1)
    ema = sum(prices[:period]) / period
    for p in prices[period:]:
        ema = p * k + ema * (1 - k)
    return round(ema, 2)

def compute_ema_series(prices, period):
    if not prices:
        return []
    series = []
    k = 2.0 / (period + 1)
    ema = None
    for idx, price in enumerate(prices):
        if idx + 1 < period:
            series.append(None)
            continue
        if idx + 1 == period:
            ema = sum(prices[:period]) / period
        else:
            ema = price * k + ema * (1 - k)
        series.append(round(ema, 2))
    return series

def compute_rsi(prices, period=14):
    if len(prices) < period + 1:
        return 50.0
    deltas = [prices[i] - prices[i-1] for i in range(1, len(prices))]
    gains = [max(d, 0) for d in deltas[-period:]]
    losses = [abs(min(d, 0)) for d in deltas[-period:]]
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)

def get_atm_strike(price):
    return round(price / 50) * 50

# ── Load option contract data for backtesting ──
def load_option_chain(expiry, interval='5m'):
    """Load all option contracts for an expiry"""
    files = [f for f in expiry_groups.get(expiry, []) if f'_{interval}.csv' in f]
    contracts = {}
    for f in files:
        parts = os.path.basename(f).replace('.csv','').split('_')
        option_type = parts[-3]
        strike = int(parts[-4])
        df = pd.read_csv(f)
        df['timestamp'] = pd.to_datetime(df['timestamp'], errors='coerce')
        df = df.dropna(subset=['timestamp']).sort_values('timestamp').drop_duplicates('timestamp').reset_index(drop=True)
        contracts[(strike, option_type)] = df
    return contracts

# ── Strategy 1: EMA 5/39 Crossover + Pullback (current) ──
def strategy_ema_5_39(spot_df, option_chain, sl_pct=7, tp_pct=35, trailing_sl_pct=0):
    """Current strategy: EMA 5/39 crossover with pullback confirmation"""
    trades = []
    closes = spot_df['close'].tolist()
    timestamps = spot_df['timestamp'].tolist()
    
    position = None  # {'type': 'CE'/'PE', 'strike': int, 'entry_price': float, 'qty': int, 'entry_idx': int, 'peak': float}
    
    for i in range(40, len(closes)):
        curr_price = closes[i]
        curr_time = timestamps[i]
        
        # Skip if outside market hours (9:15 - 15:30)
        t = curr_time.time() if hasattr(curr_time, 'time') else datetime.strptime(str(curr_time), '%Y-%m-%d %H:%M:%S').time()
        if t < datetime.strptime('09:35', '%H:%M').time() or t > datetime.strptime('14:55', '%H:%M').time():
            if position:
                # Force exit at 15:15
                pass
            continue
        
        fast_series = compute_ema_series(closes[:i+1], 5)
        slow_series = compute_ema_series(closes[:i+1], 39)
        
        if fast_series[-1] is None or slow_series[-1] is None:
            continue
        
        curr_fast = fast_series[-1]
        prev_fast = fast_series[-2]
        curr_slow = slow_series[-1]
        prev_slow = slow_series[-2]
        
        # Manage existing position
        if position:
            strike = position['strike']
            opt_type = position['type']
            key = (strike, opt_type)
            
            if key in option_chain:
                opt_data = option_chain[key]
                # Find closest candle to current time
                mask = opt_data['timestamp'] <= curr_time
                if mask.any():
                    curr_opt_price = opt_data.loc[mask, 'close'].iloc[-1]
                    position['peak'] = max(position['peak'], curr_opt_price)
                    
                    pnl_pct = (curr_opt_price - position['entry_price']) / position['entry_price'] * 100
                    
                    exit_reason = None
                    if pnl_pct <= -sl_pct:
                        exit_reason = 'SL'
                    elif pnl_pct >= tp_pct:
                        exit_reason = 'TP'
                    elif trailing_sl_pct > 0 and position['peak'] > position['entry_price']:
                        trail_price = position['peak'] * (1 - trailing_sl_pct / 100)
                        if curr_opt_price <= trail_price:
                            exit_reason = 'TSL'
                    
                    if exit_reason:
                        pnl = round((curr_opt_price - position['entry_price']) * position['qty'] - 40, 2)
                        trades.append({
                            'entry_time': str(position['entry_time']),
                            'exit_time': str(curr_time),
                            'type': opt_type,
                            'strike': strike,
                            'entry_price': position['entry_price'],
                            'exit_price': curr_opt_price,
                            'qty': position['qty'],
                            'pnl': pnl,
                            'reason': exit_reason,
                            'pnl_pct': round(pnl_pct, 2)
                        })
                        position = None
        
        # Look for new entry
        if not position:
            cross_up = prev_fast <= prev_slow and curr_fast > curr_slow
            cross_down = prev_fast >= prev_slow and curr_fast < curr_slow
            
            if cross_up:
                atm = get_atm_strike(curr_price)
                key = (atm, 'CE')
                if key in option_chain:
                    opt_data = option_chain[key]
                    mask = opt_data['timestamp'] <= curr_time
                    if mask.any():
                        entry_price = opt_data.loc[mask, 'close'].iloc[-1]
                        qty = max(1, int(20000 / (entry_price * 65))) * 65
                        position = {
                            'type': 'CE', 'strike': atm, 'entry_price': entry_price,
                            'qty': qty, 'entry_time': curr_time, 'entry_idx': i, 'peak': entry_price
                        }
            
            elif cross_down:
                atm = get_atm_strike(curr_price)
                key = (atm, 'PE')
                if key in option_chain:
                    opt_data = option_chain[key]
                    mask = opt_data['timestamp'] <= curr_time
                    if mask.any():
                        entry_price = opt_data.loc[mask, 'close'].iloc[-1]
                        qty = max(1, int(20000 / (entry_price * 65))) * 65
                        position = {
                            'type': 'PE', 'strike': atm, 'entry_price': entry_price,
                            'qty': qty, 'entry_time': curr_time, 'entry_idx': i, 'peak': entry_price
                        }
    
    return trades

# ── Strategy 2: RSI + EMA trend following ──
def strategy_rsi_ema(spot_df, option_chain, rsi_period=14, rsi_ob=65, rsi_os=35, sl_pct=7, tp_pct=35):
    """RSI oversold/overbought with EMA trend filter"""
    trades = []
    closes = spot_df['close'].tolist()
    timestamps = spot_df['timestamp'].tolist()
    
    position = None
    
    for i in range(40, len(closes)):
        curr_price = closes[i]
        curr_time = timestamps[i]
        t = curr_time.time() if hasattr(curr_time, 'time') else datetime.strptime(str(curr_time), '%Y-%m-%d %H:%M:%S').time()
        
        if t < datetime.strptime('09:35', '%H:%M').time() or t > datetime.strptime('14:55', '%H:%M').time():
            continue
        
        rsi = compute_rsi(closes[:i+1], rsi_period)
        ema_fast = compute_ema(closes[:i+1], 5)
        ema_slow = compute_ema(closes[:i+1], 21)
        
        # Manage position
        if position:
            strike = position['strike']
            opt_type = position['type']
            key = (strike, opt_type)
            
            if key in option_chain:
                opt_data = option_chain[key]
                mask = opt_data['timestamp'] <= curr_time
                if mask.any():
                    curr_opt_price = opt_data.loc[mask, 'close'].iloc[-1]
                    pnl_pct = (curr_opt_price - position['entry_price']) / position['entry_price'] * 100
                    
                    exit_reason = None
                    if pnl_pct <= -sl_pct:
                        exit_reason = 'SL'
                    elif pnl_pct >= tp_pct:
                        exit_reason = 'TP'
                    
                    if exit_reason:
                        pnl = round((curr_opt_price - position['entry_price']) * position['qty'] - 40, 2)
                        trades.append({
                            'entry_time': str(position['entry_time']),
                            'exit_time': str(curr_time),
                            'type': opt_type, 'strike': strike,
                            'entry_price': position['entry_price'], 'exit_price': curr_opt_price,
                            'qty': position['qty'], 'pnl': pnl, 'reason': exit_reason, 'pnl_pct': round(pnl_pct, 2)
                        })
                        position = None
        
        # Entry
        if not position:
            if rsi < rsi_os and ema_fast > ema_slow:
                atm = get_atm_strike(curr_price)
                key = (atm, 'CE')
                if key in option_chain:
                    opt_data = option_chain[key]
                    mask = opt_data['timestamp'] <= curr_time
                    if mask.any():
                        entry_price = opt_data.loc[mask, 'close'].iloc[-1]
                        qty = max(1, int(20000 / (entry_price * 65))) * 65
                        position = {'type': 'CE', 'strike': atm, 'entry_price': entry_price, 'qty': qty, 'entry_time': curr_time, 'entry_idx': i, 'peak': entry_price}
            
            elif rsi > rsi_ob and ema_fast < ema_slow:
                atm = get_atm_strike(curr_price)
                key = (atm, 'PE')
                if key in option_chain:
                    opt_data = option_chain[key]
                    mask = opt_data['timestamp'] <= curr_time
                    if mask.any():
                        entry_price = opt_data.loc[mask, 'close'].iloc[-1]
                        qty = max(1, int(20000 / (entry_price * 65))) * 65
                        position = {'type': 'PE', 'strike': atm, 'entry_price': entry_price, 'qty': qty, 'entry_time': curr_time, 'entry_idx': i, 'peak': entry_price}
    
    return trades

# ── Strategy 3: Breakout + Volume confirmation ──
def strategy_breakout(spot_df, option_chain, bo_bars=20, sl_pct=7, tp_pct=35):
    """Breakout above/below recent high/low"""
    trades = []
    closes = spot_df['close'].tolist()
    highs = spot_df['high'].tolist()
    lows = spot_df['low'].tolist()
    volumes = spot_df['volume'].tolist() if 'volume' in spot_df.columns else [0]*len(closes)
    timestamps = spot_df['timestamp'].tolist()
    
    position = None
    
    for i in range(bo_bars + 1, len(closes)):
        curr_price = closes[i]
        curr_time = timestamps[i]
        t = curr_time.time() if hasattr(curr_time, 'time') else datetime.strptime(str(curr_time), '%Y-%m-%d %H:%M:%S').time()
        
        if t < datetime.strptime('09:35', '%H:%M').time() or t > datetime.strptime('14:55', '%H:%M').time():
            continue
        
        recent_high = max(highs[i-bo_bars:i])
        recent_low = min(lows[i-bo_bars:i])
        avg_vol = np.mean(volumes[i-bo_bars:i]) if volumes else 0
        
        # Manage position
        if position:
            key = (position['strike'], position['type'])
            if key in option_chain:
                opt_data = option_chain[key]
                mask = opt_data['timestamp'] <= curr_time
                if mask.any():
                    curr_opt_price = opt_data.loc[mask, 'close'].iloc[-1]
                    pnl_pct = (curr_opt_price - position['entry_price']) / position['entry_price'] * 100
                    
                    exit_reason = None
                    if pnl_pct <= -sl_pct:
                        exit_reason = 'SL'
                    elif pnl_pct >= tp_pct:
                        exit_reason = 'TP'
                    
                    if exit_reason:
                        pnl = round((curr_opt_price - position['entry_price']) * position['qty'] - 40, 2)
                        trades.append({
                            'entry_time': str(position['entry_time']),
                            'exit_time': str(curr_time),
                            'type': position['type'], 'strike': position['strike'],
                            'entry_price': position['entry_price'], 'exit_price': curr_opt_price,
                            'qty': position['qty'], 'pnl': pnl, 'reason': exit_reason, 'pnl_pct': round(pnl_pct, 2)
                        })
                        position = None
        
        # Entry
        if not position:
            if curr_price > recent_high and volumes[i] > avg_vol * 1.2:
                atm = get_atm_strike(curr_price)
                key = (atm, 'CE')
                if key in option_chain:
                    opt_data = option_chain[key]
                    mask = opt_data['timestamp'] <= curr_time
                    if mask.any():
                        entry_price = opt_data.loc[mask, 'close'].iloc[-1]
                        qty = max(1, int(20000 / (entry_price * 65))) * 65
                        position = {'type': 'CE', 'strike': atm, 'entry_price': entry_price, 'qty': qty, 'entry_time': curr_time, 'entry_idx': i, 'peak': entry_price}
            
            elif curr_price < recent_low and volumes[i] > avg_vol * 1.2:
                atm = get_atm_strike(curr_price)
                key = (atm, 'PE')
                if key in option_chain:
                    opt_data = option_chain[key]
                    mask = opt_data['timestamp'] <= curr_time
                    if mask.any():
                        entry_price = opt_data.loc[mask, 'close'].iloc[-1]
                        qty = max(1, int(20000 / (entry_price * 65))) * 65
                        position = {'type': 'PE', 'strike': atm, 'entry_price': entry_price, 'qty': qty, 'entry_time': curr_time, 'entry_idx': i, 'peak': entry_price}
    
    return trades

# ── Strategy 4: VWAP Mean Reversion ──
def strategy_vwap_reversion(spot_df, option_chain, sl_pct=7, tp_pct=35):
    """Buy dips to VWAP in uptrend, sell rallies in downtrend"""
    trades = []
    closes = spot_df['close'].tolist()
    highs = spot_df['high'].tolist()
    lows = spot_df['low'].tolist()
    volumes = spot_df['volume'].tolist() if 'volume' in spot_df.columns else [1]*len(closes)
    timestamps = spot_df['timestamp'].tolist()
    
    position = None
    
    for i in range(40, len(closes)):
        curr_price = closes[i]
        curr_time = timestamps[i]
        t = curr_time.time() if hasattr(curr_time, 'time') else datetime.strptime(str(curr_time), '%Y-%m-%d %H:%M:%S').time()
        
        if t < datetime.strptime('09:35', '%H:%M').time() or t > datetime.strptime('14:55', '%H:%M').time():
            continue
        
        # Calculate VWAP for the day
        day_start = i
        while day_start > 0:
            prev_t = timestamps[day_start-1]
            prev_time = prev_t.time() if hasattr(prev_t, 'time') else datetime.strptime(str(prev_t), '%Y-%m-%d %H:%M:%S').time()
            curr_t = timestamps[day_start]
            curr_time_check = curr_t.time() if hasattr(curr_t, 'time') else datetime.strptime(str(curr_t), '%Y-%m-%d %H:%M:%S').time()
            if prev_time < datetime.strptime('09:15', '%H:%M').time() and curr_time_check >= datetime.strptime('09:15', '%H:%M').time():
                break
            day_start -= 1
        
        day_closes = closes[day_start:i+1]
        day_volumes = volumes[day_start:i+1]
        day_highs = highs[day_start:i+1]
        day_lows = lows[day_start:i+1]
        
        typical_prices = [(h + l + c) / 3 for h, l, c in zip(day_highs, day_lows, day_closes)]
        vwap = sum(tp * v for tp, v in zip(typical_prices, day_volumes)) / max(1, sum(day_volumes))
        
        ema_trend = compute_ema(closes[:i+1], 21)
        
        # Manage position
        if position:
            key = (position['strike'], position['type'])
            if key in option_chain:
                opt_data = option_chain[key]
                mask = opt_data['timestamp'] <= curr_time
                if mask.any():
                    curr_opt_price = opt_data.loc[mask, 'close'].iloc[-1]
                    pnl_pct = (curr_opt_price - position['entry_price']) / position['entry_price'] * 100
                    
                    exit_reason = None
                    if pnl_pct <= -sl_pct:
                        exit_reason = 'SL'
                    elif pnl_pct >= tp_pct:
                        exit_reason = 'TP'
                    
                    if exit_reason:
                        pnl = round((curr_opt_price - position['entry_price']) * position['qty'] - 40, 2)
                        trades.append({
                            'entry_time': str(position['entry_time']),
                            'exit_time': str(curr_time),
                            'type': position['type'], 'strike': position['strike'],
                            'entry_price': position['entry_price'], 'exit_price': curr_opt_price,
                            'qty': position['qty'], 'pnl': pnl, 'reason': exit_reason, 'pnl_pct': round(pnl_pct, 2)
                        })
                        position = None
        
        # Entry: price dips to VWAP in uptrend
        if not position:
            if curr_price <= vwap * 1.002 and curr_price > ema_trend:
                atm = get_atm_strike(curr_price)
                key = (atm, 'CE')
                if key in option_chain:
                    opt_data = option_chain[key]
                    mask = opt_data['timestamp'] <= curr_time
                    if mask.any():
                        entry_price = opt_data.loc[mask, 'close'].iloc[-1]
                        qty = max(1, int(20000 / (entry_price * 65))) * 65
                        position = {'type': 'CE', 'strike': atm, 'entry_price': entry_price, 'qty': qty, 'entry_time': curr_time, 'entry_idx': i, 'peak': entry_price}
            
            elif curr_price >= vwap * 0.998 and curr_price < ema_trend:
                atm = get_atm_strike(curr_price)
                key = (atm, 'PE')
                if key in option_chain:
                    opt_data = option_chain[key]
                    mask = opt_data['timestamp'] <= curr_time
                    if mask.any():
                        entry_price = opt_data.loc[mask, 'close'].iloc[-1]
                        qty = max(1, int(20000 / (entry_price * 65))) * 65
                        position = {'type': 'PE', 'strike': atm, 'entry_price': entry_price, 'qty': qty, 'entry_time': curr_time, 'entry_idx': i, 'peak': entry_price}
    
    return trades

# ── Analyze results ──
def analyze_trades(trades, strategy_name):
    if not trades:
        print("\n=== {} ===".format(strategy_name))
        print("No trades generated")
        return None
    
    df = pd.DataFrame(trades)
    total_pnl = df['pnl'].sum()
    wins = df[df['pnl'] > 0]
    losses = df[df['pnl'] <= 0]
    win_rate = len(wins) / len(df) * 100 if len(df) > 0 else 0
    avg_win = wins['pnl'].mean() if len(wins) > 0 else 0
    avg_loss = losses['pnl'].mean() if len(losses) > 0 else 0
    profit_factor = abs(wins['pnl'].sum() / losses['pnl'].sum()) if losses['pnl'].sum() != 0 else float('inf')
    
    # Max drawdown
    cumulative = df['pnl'].cumsum()
    rolling_max = cumulative.cummax()
    drawdown = cumulative - rolling_max
    max_dd = drawdown.min()
    
    # Consecutive wins/losses
    df['win_flag'] = (df['pnl'] > 0).astype(int)
    max_consec_wins = 0
    max_consec_losses = 0
    curr_wins = 0
    curr_losses = 0
    for flag in df['win_flag']:
        if flag == 1:
            curr_wins += 1
            curr_losses = 0
            max_consec_wins = max(max_consec_wins, curr_wins)
        else:
            curr_losses += 1
            curr_wins = 0
            max_consec_losses = max(max_consec_losses, curr_losses)
    
    print("\n=== {} ===".format(strategy_name))
    print("Total trades: {}".format(len(df)))
    print("Total PnL: Rs. {:.2f}".format(total_pnl))
    print("Win rate: {:.1f}%".format(win_rate))
    print("Avg win: Rs. {:.2f}".format(avg_win))
    print("Avg loss: Rs. {:.2f}".format(avg_loss))
    print("Profit factor: {:.2f}".format(profit_factor))
    print("Max drawdown: Rs. {:.2f}".format(max_dd))
    print("Max consec wins: {}".format(max_consec_wins))
    print("Max consec losses: {}".format(max_consec_losses))
    print("Wins: {} | Losses: {}".format(len(wins), len(losses)))
    
    # Exit reason breakdown
    reasons = df.groupby('reason')['pnl'].agg(['sum', 'count'])
    print("\nExit breakdown:")
    for reason, row in reasons.iterrows():
        print("  {}: {} trades, PnL Rs. {:.2f}".format(reason, int(row['count']), row['sum']))
    
    return {
        'strategy': strategy_name, 'trades': len(df), 'pnl': round(total_pnl, 2),
        'win_rate': round(win_rate, 1), 'avg_win': round(avg_win, 2), 'avg_loss': round(avg_loss, 2),
        'profit_factor': round(profit_factor, 2), 'max_dd': round(max_dd, 2)
    }

# ── Run backtests on each expiry ──
print("\n\n========================================")
print("  BACKTESTING ON ACTUAL OPTIONS DATA")
print("========================================\n")

all_results = []

# Test on expiry 20260519 (most complete - 56 contracts, 5m)
for expiry in ['20260519', '20260512', '20260505']:
    print("\n\n########################################")
    print("# EXPIRY: {}".format(expiry))
    print("########################################")
    
    chain = load_option_chain(expiry, '5m')
    print("Loaded {} contracts".format(len(chain)))
    
    # Get the date range for this expiry's data
    all_timestamps = []
    for key, df in chain.items():
        all_timestamps.extend(df['timestamp'].tolist())
    
    if not all_timestamps:
        print("No data for expiry {}".format(expiry))
        continue
    
    min_ts = min(all_timestamps)
    max_ts = max(all_timestamps)
    print("Data range: {} to {}".format(min_ts, max_ts))
    
    # Filter spot data to match
    spot_mask = (spot_5m['timestamp'] >= min_ts) & (spot_5m['timestamp'] <= max_ts)
    spot_subset = spot_5m[spot_mask].reset_index(drop=True)
    
    if spot_subset.empty:
        # Try 3m
        spot_mask = (spot_3m['timestamp'] >= min_ts) & (spot_3m['timestamp'] <= max_ts)
        spot_subset = spot_3m[spot_mask].reset_index(drop=True)
        print("Using 3m spot data: {} rows".format(len(spot_subset)))
    else:
        print("Using 5m spot data: {} rows".format(len(spot_subset)))
    
    if spot_subset.empty:
        print("No matching spot data!")
        continue
    
    # Run all strategies
    for sl, tp in [(7, 35), (10, 30), (5, 25), (8, 40)]:
        trades = strategy_ema_5_39(spot_subset, chain, sl_pct=sl, tp_pct=tp)
        r = analyze_trades(trades, "EMA 5/39 (SL={}%, TP={}%)".format(sl, tp))
        if r:
            r['expiry'] = expiry
            all_results.append(r)
    
    for sl, tp in [(7, 35), (10, 30), (5, 25)]:
        trades = strategy_rsi_ema(spot_subset, chain, sl_pct=sl, tp_pct=tp)
        r = analyze_trades(trades, "RSI+EMA (SL={}%, TP={}%)".format(sl, tp))
        if r:
            r['expiry'] = expiry
            all_results.append(r)
    
    for sl, tp in [(7, 35), (10, 30)]:
        trades = strategy_breakout(spot_subset, chain, sl_pct=sl, tp_pct=tp)
        r = analyze_trades(trades, "Breakout (SL={}%, TP={}%)".format(sl, tp))
        if r:
            r['expiry'] = expiry
            all_results.append(r)
    
    for sl, tp in [(7, 35), (10, 30)]:
        trades = strategy_vwap_reversion(spot_subset, chain, sl_pct=sl, tp_pct=tp)
        r = analyze_trades(trades, "VWAP Reversion (SL={}%, TP={}%)".format(sl, tp))
        if r:
            r['expiry'] = expiry
            all_results.append(r)

# ── Summary ──
print("\n\n========================================")
print("  OVERALL SUMMARY")
print("========================================\n")

if all_results:
    results_df = pd.DataFrame(all_results)
    results_df = results_df.sort_values('pnl', ascending=False)
    
    print("Top 10 configurations by PnL:")
    print("-" * 100)
    print("{:<40} {:<10} {:<12} {:<10} {:<12} {:<10}".format(
        "Strategy", "Expiry", "PnL", "Win Rate", "Profit Factor", "Max DD"))
    print("-" * 100)
    for _, row in results_df.head(10).iterrows():
        print("{:<40} {:<10} Rs.{:<10} {:<10} {:<12} Rs.{:<10}".format(
            row['strategy'][:40], str(row['expiry'])[:10], 
            str(row['pnl'])[:10], str(row['win_rate'][:10])+'%',
            str(row['profit_factor'])[:12], str(row['max_dd'])[:10]))
    
    # Best by strategy type
    print("\n\nBest configuration per strategy type:")
    print("-" * 80)
    for strat_type in ['EMA 5/39', 'RSI+EMA', 'Breakout', 'VWAP']:
        matches = results_df[results_df['strategy'].str.contains(strat_type)]
        if not matches.empty:
            best = matches.loc[matches['pnl'].idxmax()]
            print("\n{}:".format(strat_type))
            print("  Best: {}".format(best['strategy']))
            print("  Expiry: {} | PnL: Rs. {} | Win Rate: {}% | PF: {} | Max DD: Rs. {}".format(
                best['expiry'], best['pnl'], best['win_rate'], best['profit_factor'], best['max_dd']))

print("\n\n=== ANALYSIS COMPLETE ===")
