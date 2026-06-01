"""
Nifty Bot Trade Notifier - Standalone Script
Polls the bot's API and writes new trade alerts to a JSON file.
Run: python trade_notifier.py
"""
import requests
import time
import json
import datetime
import os
import sys

# ── Config ──
BOT_API = "http://localhost:5000"
POLL_INTERVAL = 15  # seconds
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(SCRIPT_DIR, "notifier_state.json")
ALERTS_FILE = os.path.join(SCRIPT_DIR, "pending_alerts.json")

def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except:
        return default

def save_json(path, data):
    with open(path, "w") as f:
        json.dump(data, f, indent=2)

def fmt_rs(amount):
    sign = "+" if amount >= 0 else ""
    return f"₹{sign}{amount:,.2f}"

def check_trades():
    state = load_json(STATE_FILE, {"seen_trade_ids": []})
    alerts = load_json(ALERTS_FILE, [])
    
    try:
        resp = requests.get(f"{BOT_API}/api/trades?limit=50", timeout=5)
        trades = resp.json()
    except Exception as e:
        print(f"[ERROR] Cannot reach bot API: {e}")
        return
    
    seen = set(state.get("seen_trade_ids", []))
    
    for t in trades:
        tid = t.get("id")
        if tid not in seen:
            seen.add(tid)
            ts = t.get("timestamp", "")
            try:
                dt = datetime.datetime.fromisoformat(ts)
                time_str = dt.strftime("%H:%M:%S")
            except:
                time_str = ts
            
            if t.get("type") == "ENTRY":
                msg = (
                    f"🔔 TRADE ENTRY\n"
                    f"{t.get('option_type')} Strike {t.get('strike')}\n"
                    f"Entry: {fmt_rs(t.get('entry_price', 0))}\n"
                    f"Qty: {t.get('qty')}\n"
                    f"Time: {time_str}\n"
                    f"Reason: {t.get('reason', '')}"
                )
                alerts.append({"type": "ENTRY", "message": msg, "timestamp": ts})
                print(f"[ENTRY] {t.get('option_type')} {t.get('strike')} @ {t.get('entry_price')}")
            
            elif t.get("type") == "EXIT":
                pnl = t.get("pnl", 0)
                pnl_emoji = "✅" if pnl > 0 else "❌" if pnl < 0 else "➖"
                msg = (
                    f"{pnl_emoji} TRADE EXIT\n"
                    f"{t.get('option_type')} Strike {t.get('strike')}\n"
                    f"Entry: {fmt_rs(t.get('entry_price', 0))}\n"
                    f"Exit: {fmt_rs(t.get('exit_price', 0))}\n"
                    f"Qty: {t.get('qty')}\n"
                    f"P&L: {fmt_rs(pnl)}\n"
                    f"Time: {time_str}\n"
                    f"Reason: {t.get('reason', '')}"
                )
                alerts.append({"type": "EXIT", "message": msg, "timestamp": ts})
                print(f"[EXIT] {t.get('option_type')} {t.get('strike')} PnL: {pnl}")
    
    state["seen_trade_ids"] = list(seen)[-200:]
    save_json(STATE_FILE, state)
    save_json(ALERTS_FILE, alerts)

def main():
    print("=" * 50)
    print("Nifty Bot Trade Notifier")
    print(f"API: {BOT_API}")
    print(f"Poll: {POLL_INTERVAL}s")
    print(f"Alerts → {ALERTS_FILE}")
    print("=" * 50)
    
    # Initialize baseline
    state = load_json(STATE_FILE, {"seen_trade_ids": []})
    if not state.get("seen_trade_ids"):
        print("[INIT] Loading existing trades as baseline...")
        try:
            resp = requests.get(f"{BOT_API}/api/trades?limit=50", timeout=5)
            trades = resp.json()
            state["seen_trade_ids"] = [t.get("id") for t in trades if t.get("id")]
            save_json(STATE_FILE, state)
            print(f"[INIT] Baseline: {len(state['seen_trade_ids'])} trades ignored")
        except Exception as e:
            print(f"[ERROR] Cannot reach bot: {e}")
            sys.exit(1)
    
    print("[RUNNING] Watching for new trades... (Ctrl+C to stop)")
    while True:
        try:
            check_trades()
        except Exception as e:
            print(f"[ERROR] {e}")
        time.sleep(POLL_INTERVAL)

if __name__ == "__main__":
    main()
