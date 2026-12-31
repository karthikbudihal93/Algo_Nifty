"""
Nifty Options Algo Trading Bot — Flask Server
Run: python app.py
"""
from flask import Flask, render_template, jsonify, request
from flask_cors import CORS
import threading, time, datetime, json, os, random, logging, base64, requests, csv
from dhanhq import DhanContext, dhanhq
import pandas as pd

try:
    from dhanhq import DhanLogin
except ImportError:
    DhanLogin = None

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

try:
    import yfinance as yf
except ImportError:
    yf = None

app = Flask(__name__)
allowed_origins = [origin.strip() for origin in os.getenv(
    "ALGO_NIFTY_ALLOWED_ORIGINS",
    "http://127.0.0.1:5000,http://localhost:5000",
).split(",") if origin.strip()]
CORS(app, resources={r"/api/*": {"origins": allowed_origins}})

APP_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(APP_DIR)
DATA_DIR = os.path.join(REPO_ROOT, "data")
LOGS_DIR = os.path.join(REPO_ROOT, "logs")

# ─────────────────────────────────────────
# Global state
# ─────────────────────────────────────────
bot_state = {
    "running": False,
    "mode": "paper",          # paper | live
    "status": "idle",
    "nifty_price": 24150.0,
    "portfolio": 10000.0,
    "today_pnl": 0.0,
    "total_pnl": 0.0,
    "trades_today": 0,
    "total_trades": 0,
    "wins": 0,
    "open_position": None,
    "signals": {
        "rsi": {"value": 50.0, "signal": "neutral"},
        "ma":  {"fast": 0.0, "slow": 0.0, "signal": "neutral"},
        "breakout": {"high": 0.0, "low": 0.0, "signal": "neutral"},
        "pullback": {"signal": "neutral", "lookback": 6, "ema_buffer_pct": 0.5, "recent_min": 0.0, "recent_max": 0.0},
        "combined": "neutral",
        "selected": "neutral",
        "selected_source": "classic",
        "strategy_mode": "scalping",
    },
    "last_update": None,
    "last_live_price_update": None,
    "market_snapshot": None,
    "market_snapshot_updated_at": None,
    "last_daily_reset_date": None,
    "blocked_reason": None,
    "market_data_warning": None,
    "last_trade_exit_at": None,
    "cooldown_until": None,
}

trade_log   = []    # paper/live trades
bt_results  = {}    # last backtest result
config      = {}    # strategy config
dhan        = None  # Dhan API instance
security_master_df = None
option_master_df = None
option_contract_index = {}
nearest_expiry_cache = {}
option_archive_cache = {}
ltp_rate_limit_until = {}
latest_live_market_snapshot = None
latest_live_market_snapshot_at = None
latest_live_expiry = None
live_data_lock = threading.Lock()
live_price_collector_started = False
option_chain_collector_started = False
LIVE_MARKET_STALE_SECONDS = 30

collector_state = {
    "running": False,
    "last_run": None,
    "last_success": None,
    "last_error": None,
    "source": None,
    "spot_security_id": "13",
    "current_atm_strike": None,
    "current_expiry": None,
    "contracts": [],
}

last_dhan_token_renewal_at = 0.0
last_dhan_token_renewal_attempt_at = 0.0
config_mtime = None

CONFIG_FILE = os.path.join(DATA_DIR, "config.json")
TRADE_CSV_FILE = os.path.join(LOGS_DIR, "trades.csv")
LEGACY_TRADE_JSON_FILE = os.path.join(LOGS_DIR, "trades.json")
SCALP_TRADE_JSON_FILE = os.path.join(LOGS_DIR, "trades_scalp_5s.json")
HISTORICAL_DATA_FILE = os.path.join(DATA_DIR, "nifty_50_daily.csv")
DHAN_DATA_DIR = os.path.join(DATA_DIR, "dhan")
DHAN_SECURITY_MASTER_FILE = os.path.join(DHAN_DATA_DIR, "security_id_list.csv")
DHAN_SPOT_5M_FILE = os.path.join(DHAN_DATA_DIR, "nifty_spot_5m.csv")
ATM_SPOT_5M_FILE = os.path.join(DHAN_DATA_DIR, "nifty_atm_5m.csv")
DHAN_OPTIONS_DIR = os.path.join(DHAN_DATA_DIR, "options")
LIVE_OPTION_TICKS_FILE = os.path.join(DHAN_DATA_DIR, "nifty_option_live_ticks.csv")
LIVE_OPTION_CANDLES_3M_FILE = os.path.join(DHAN_DATA_DIR, "nifty_option_live_3m.csv")
LIVE_OPTION_CANDLES_5M_FILE = os.path.join(DHAN_DATA_DIR, "nifty_option_live_5m.csv")
LIVE_PNL_TICKS_FILE = os.path.join(DHAN_DATA_DIR, "nifty_option_live_pnl.csv")
DATA_SPOT_5M_FILE = os.path.join(DATA_DIR, "nifty_spot_5m.csv")
DATA_ATM_5M_FILE = os.path.join(DATA_DIR, "nifty_atm_5m.csv")
DHAN_RENEW_URL = "https://api.dhan.co/v2/RenewToken"
TOKEN_RENEWAL_BUFFER_SECONDS = 120
MAX_DAILY_LOSS_PCT = 50

DEFAULT_CONFIG = {
    "underlying": "NIFTY 50",
    "expiry": "weekly",
    "selected_expiry": "",
    "strike_type": "1ITM",
    "lots": 1,
    "lot_size": 65,
    "option_type": "AUTO",
    "sl_pct": 8,
    "tp_pct": 24,
    "trailing_sl_pct": 2,
    "max_daily_loss_pct": 25,
    "rsi_period": 14,
    "rsi_overbought": 60,
    "rsi_oversold": 40,
    "ma_fast": 5,
    "ma_slow": 39,
    "breakout_bars": 30,
    "strategy_mode": "scalping",
    "pullback_lookback_bars": 6,
    "pullback_ema_buffer_pct": 0.5,
    "scalping_lookback_bars": 4,
    "scalping_ema_buffer_pct": 0.25,
    "scalping_sl_pct": 4,
    "scalping_tp_pct": 7,
    "scalping_trailing_sl_pct": 2,
    "scalping_trailing_activation_pct": 0,
    "scalping_cooldown_seconds": 120,
    "signal_logic": "OR",
    "entry_start": "09:30",
    "entry_end": "15:00",
    "force_exit": "15:15",
    "candle_interval": 3,
    "use_breakout": False,
    "use_rsi": True,
    "use_ma": True,
    "auto_start_bot_on_launch": True,
    "auto_start_mode": "paper",
    "auto_start_time": "09:15",
    "dhan_client_id": "",
    "dhan_access_token": "",
    "dhan_token_refresh_interval_seconds": 43200,
    "live_price_poll_interval_seconds": 5,
    "live_order_product_type": "INTRADAY",
    "initial_capital": 100000
}

# ─────────────────────────────────────────
# Helpers — file I/O
# ─────────────────────────────────────────
def load_config():
    global config, config_mtime, last_dhan_token_renewal_at, last_dhan_token_renewal_attempt_at
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE) as f:
            config = json.load(f)
        config_mtime = os.path.getmtime(CONFIG_FILE)
    else:
        config = DEFAULT_CONFIG.copy()
        save_config()
    for key, value in DEFAULT_CONFIG.items():
        config.setdefault(key, value)
    if str(config.get("underlying", "")).upper().startswith("NIFTY"):
        config["lot_size"] = 65
    if "max_daily_loss_pct" not in config:
        legacy_abs = safe_float(config.get("max_daily_loss"))
        config["max_daily_loss_pct"] = 10 if legacy_abs is None else 10
    config.pop("max_daily_loss", None)
    config["max_daily_loss_pct"] = min(MAX_DAILY_LOSS_PCT, max(0, int(safe_float(config.get("max_daily_loss_pct"), 10) or 10)))
    config["sl_pct"] = max(0.0, safe_float(config.get("sl_pct", 12), 12.0) or 12.0)
    config["tp_pct"] = max(0.0, safe_float(config.get("tp_pct", 24), 24.0) or 24.0)
    config["trailing_sl_pct"] = max(0.0, safe_float(config.get("trailing_sl_pct", 2), 2.0) or 2.0)
    config["scalping_sl_pct"] = max(0.0, safe_float(config.get("scalping_sl_pct", 2), 2.0) or 2.0)
    config["scalping_tp_pct"] = max(0.0, safe_float(config.get("scalping_tp_pct", 7), 7.0) or 7.0)
    config["scalping_trailing_sl_pct"] = normalize_percent_setting(config.get("scalping_trailing_sl_pct", 2), 2.0, 0.0, 100.0)
    config["scalping_trailing_activation_pct"] = normalize_percent_setting(config.get("scalping_trailing_activation_pct", 0), 0.0, 0.0, 500.0)
    config["scalping_cooldown_seconds"] = max(0, int(safe_float(config.get("scalping_cooldown_seconds"), 120) or 120))
    config["live_price_poll_interval_seconds"] = max(1, int(safe_float(config.get("live_price_poll_interval_seconds"), 5) or 5))
    selected_expiry = pd.to_datetime(config.get("selected_expiry"), errors="coerce")
    config["selected_expiry"] = selected_expiry.date().isoformat() if pd.notna(selected_expiry) else ""
    if config.get("dhan_access_token") and last_dhan_token_renewal_at == 0.0:
        last_dhan_token_renewal_at = time.time()
    if config.get("dhan_access_token") and last_dhan_token_renewal_attempt_at == 0.0:
        last_dhan_token_renewal_attempt_at = time.time()

def normalize_percent_setting(value, default, minimum=0.0, maximum=None):
    pct = safe_float(value, default)
    if pct is None:
        pct = default
    pct = max(minimum, float(pct))
    if maximum is not None:
        pct = min(maximum, pct)
    return round(pct, 2)

def get_risk_profile(cfg=None, strategy_mode=None):
    source = cfg or config
    mode = str(strategy_mode or source.get("strategy_mode", "scalping") or "scalping").strip().lower()
    if mode == "scalping":
        return {
            "strategy_mode": "scalping",
            "sl_pct": normalize_percent_setting(source.get("scalping_sl_pct", 2), 2.0, 0.0, 100.0),
            "tp_pct": normalize_percent_setting(source.get("scalping_tp_pct", 7), 7.0, 0.0, 500.0),
            "trailing_sl_pct": normalize_percent_setting(source.get("scalping_trailing_sl_pct", 2), 2.0, 0.0, 100.0),
            "trailing_activation_pct": normalize_percent_setting(source.get("scalping_trailing_activation_pct", 0), 0.0, 0.0, 500.0),
        }
    return {
        "strategy_mode": mode,
        "sl_pct": normalize_percent_setting(source.get("sl_pct", 12), 12.0, 0.0, 100.0),
        "tp_pct": normalize_percent_setting(source.get("tp_pct", 24), 24.0, 0.0, 500.0),
        "trailing_sl_pct": normalize_percent_setting(source.get("trailing_sl_pct", 2), 2.0, 0.0, 100.0),
        "trailing_activation_pct": 0.0,
    }

def apply_risk_profile(target, risk_profile):
    if not isinstance(target, dict) or not isinstance(risk_profile, dict):
        return target
    target["strategy_mode"] = risk_profile.get("strategy_mode", target.get("strategy_mode"))
    target["sl_pct"] = risk_profile.get("sl_pct", target.get("sl_pct"))
    target["tp_pct"] = risk_profile.get("tp_pct", target.get("tp_pct"))
    target["trailing_sl_pct"] = risk_profile.get("trailing_sl_pct", target.get("trailing_sl_pct"))
    target["trailing_activation_pct"] = risk_profile.get("trailing_activation_pct", target.get("trailing_activation_pct"))
    return target

def save_config():
    global config_mtime
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w") as f:
        json.dump(config, f, indent=2)
    config_mtime = os.path.getmtime(CONFIG_FILE)

def reload_config_if_changed():
    global config_mtime, dhan, last_dhan_token_renewal_at, last_dhan_token_renewal_attempt_at
    if not os.path.exists(CONFIG_FILE):
        return
    latest_mtime = os.path.getmtime(CONFIG_FILE)
    if config_mtime is None or latest_mtime > config_mtime:
        old_client_id = str(config.get("dhan_client_id", "")).strip()
        old_access_token = str(config.get("dhan_access_token", "")).strip()
        load_config()
        new_client_id = str(config.get("dhan_client_id", "")).strip()
        new_access_token = str(config.get("dhan_access_token", "")).strip()
        if old_client_id != new_client_id or old_access_token != new_access_token:
            dhan = None
            last_dhan_token_renewal_at = time.time()
            last_dhan_token_renewal_attempt_at = time.time()
            logger.info("Reloaded updated Dhan credentials from config.json.")

def _trade_cell_to_text(value):
    if value is None:
        return ""
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    try:
        return json.dumps(value, ensure_ascii=False)
    except TypeError:
        return str(value)

def _trade_cell_from_text(text):
    if text in (None, ""):
        return None
    try:
        return json.loads(text)
    except Exception:
        return text

def _load_trade_rows_from_csv(path):
    rows = []
    with open(path, "r", newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            decoded = {}
            for key, value in row.items():
                if key in (None, ""):
                    continue
                decoded[key] = _trade_cell_from_text(value)
            rows.append(decoded)
    return rows

def _load_trade_rows_from_json(path):
    with open(path, "r", encoding="utf-8") as f:
        rows = json.load(f)
    return rows if isinstance(rows, list) else []

def _trade_identity(entry):
    return tuple(str(entry.get(key) or "") for key in (
        "timestamp",
        "type",
        "mode",
        "option_type",
        "strike",
        "entry_price",
        "exit_price",
        "qty",
        "pnl",
        "reason",
    ))

def is_valid_trade_row(entry):
    if not isinstance(entry, dict):
        return False
    trade_type = str(entry.get("type") or "").upper()
    if trade_type not in ("ENTRY", "EXIT"):
        return False
    trade_ts = pd.to_datetime(entry.get("timestamp"), errors="coerce")
    if pd.isna(trade_ts):
        return False
    option_type = str(entry.get("option_type") or "").upper()
    if option_type not in ("CE", "PE"):
        return False
    if safe_float(entry.get("entry_price")) is None:
        return False
    if safe_float(entry.get("qty")) is None:
        return False
    return True

def _trade_sort_key(entry):
    return (
        safe_float(entry.get("id"), 0) or 0,
        str(entry.get("timestamp") or ""),
    )

def get_paper_reset_at():
    reset_at = pd.to_datetime(config.get("paper_reset_at"), errors="coerce")
    return reset_at.to_pydatetime() if pd.notna(reset_at) else None

def trade_is_after_reset(trade, reset_at=None):
    reset_at = reset_at if reset_at is not None else get_paper_reset_at()
    if reset_at is None:
        return True
    trade_ts = pd.to_datetime(trade.get("timestamp"), errors="coerce")
    if pd.isna(trade_ts):
        return False
    return trade_ts.to_pydatetime() >= reset_at

def realized_trades_for_metrics():
    reset_at = get_paper_reset_at()
    return [
        t for t in trade_log
        if str(t.get("type")) == "EXIT" and trade_is_after_reset(t, reset_at)
    ]

def _normalize_trade_rows(rows):
    unique = {}
    for row in rows:
        if is_valid_trade_row(row):
            unique[_trade_identity(row)] = row
    ordered = sorted(
        unique.values(),
        key=lambda row: (
            str(row.get("timestamp") or ""),
            safe_float(row.get("id"), 0) or 0,
        ),
    )
    for idx, row in enumerate(ordered, start=1):
        row["id"] = idx
    return list(reversed(ordered))

def load_trades():
    global trade_log
    loaded_rows = []
    csv_rows = []
    if os.path.exists(TRADE_CSV_FILE):
        csv_rows = _load_trade_rows_from_csv(TRADE_CSV_FILE)
        loaded_rows.extend(csv_rows)
    for path in (LEGACY_TRADE_JSON_FILE, SCALP_TRADE_JSON_FILE):
        if os.path.exists(path):
            loaded_rows.extend(_load_trade_rows_from_json(path))
    trade_log = _normalize_trade_rows(loaded_rows)
    if loaded_rows and (not os.path.exists(TRADE_CSV_FILE) or len(trade_log) != len(csv_rows)):
        save_trades()

def restore_bot_metrics_from_trades():
    initial_capital = config.get("initial_capital", 10000)
    today = datetime.date.today()

    realized_trades = realized_trades_for_metrics()
    total_pnl = round(sum(safe_float(t.get("pnl"), 0.0) or 0.0 for t in realized_trades), 2)
    today_realized = [
        t for t in realized_trades
        if parse_iso_date(str(t.get("timestamp", ""))[:10], fallback=None) == today
    ]
    today_pnl = round(sum(safe_float(t.get("pnl"), 0.0) or 0.0 for t in today_realized), 2)

    bot_state["today_pnl"] = today_pnl
    bot_state["total_pnl"] = total_pnl
    bot_state["portfolio"] = round(initial_capital + total_pnl, 2)
    bot_state["total_trades"] = len(realized_trades)
    bot_state["trades_today"] = len(today_realized)
    bot_state["wins"] = sum(1 for t in realized_trades if (safe_float(t.get("pnl"), 0.0) or 0.0) > 0)

def refresh_daily_metrics_from_trades(today=None):
    today = today or datetime.date.today()
    realized_trades = realized_trades_for_metrics()
    today_realized = [
        t for t in realized_trades
        if parse_iso_date(str(t.get("timestamp", ""))[:10], fallback=None) == today
    ]
    bot_state["today_pnl"] = round(sum(safe_float(t.get("pnl"), 0.0) or 0.0 for t in today_realized), 2)
    bot_state["trades_today"] = len(today_realized)

def reset_daily_metrics_if_due(now=None):
    now = now or datetime.datetime.now()
    reset_time = datetime.time(9, 0)
    today_key = now.date().isoformat()
    if now.time() < reset_time or bot_state.get("last_daily_reset_date") == today_key:
        return False

    refresh_daily_metrics_from_trades(now.date())
    bot_state["last_daily_reset_date"] = today_key
    if bot_state.get("blocked_reason") and "Daily loss limit" in str(bot_state.get("blocked_reason")):
        bot_state["blocked_reason"] = None
    bot_state["last_update"] = now.isoformat()
    logger.info(
        "Daily P&L counters reset/refreshed for %s at %s. today_pnl=%s trades_today=%s",
        today_key,
        now.strftime("%H:%M:%S"),
        bot_state.get("today_pnl"),
        bot_state.get("trades_today"),
    )
    return True

def restore_open_position_from_trades():
    open_trade = None
    ordered_trades = sorted(
        [t for t in trade_log if isinstance(t, dict) and trade_is_after_reset(t)],
        key=lambda t: (
            safe_float(t.get("id"), 0) or 0,
            str(t.get("timestamp") or ""),
        ),
    )

    for trade in ordered_trades:
        trade_type = str(trade.get("type") or "").upper()
        if trade_type == "ENTRY":
            open_trade = trade
        elif trade_type == "EXIT":
            open_trade = None

    if not open_trade:
        bot_state["open_position"] = None
        return

    entry_price = round(safe_float(open_trade.get("entry_price"), 0.0) or 0.0, 2)
    current_price = round(safe_float(open_trade.get("current_price"), entry_price) or entry_price, 2)
    qty = int(safe_float(open_trade.get("qty"), 0) or 0)
    lot_size = int(safe_float(config.get("lot_size"), 65) or 65)
    restored_risk = {
        "strategy_mode": str(open_trade.get("strategy_mode") or config.get("strategy_mode", "scalping") or "scalping").strip().lower(),
        "sl_pct": normalize_percent_setting(open_trade.get("sl_pct"), get_risk_profile(config, open_trade.get("strategy_mode"))["sl_pct"]),
        "tp_pct": normalize_percent_setting(open_trade.get("tp_pct"), get_risk_profile(config, open_trade.get("strategy_mode"))["tp_pct"]),
        "trailing_sl_pct": normalize_percent_setting(open_trade.get("trailing_sl_pct"), get_risk_profile(config, open_trade.get("strategy_mode"))["trailing_sl_pct"]),
        "trailing_activation_pct": normalize_percent_setting(open_trade.get("trailing_activation_pct"), get_risk_profile(config, open_trade.get("strategy_mode"))["trailing_activation_pct"]),
    }

    bot_state["mode"] = str(open_trade.get("mode") or bot_state.get("mode") or "paper")
    bot_state["open_position"] = {
        "option_type": open_trade.get("option_type"),
        "strike": open_trade.get("strike"),
        "security_id": str(open_trade.get("security_id") or ""),
        "expiry": open_trade.get("expiry"),
        "entry_price": entry_price,
        "current_price": current_price,
        "peak_price": current_price,
        "qty": qty,
        "lots": max(1, qty // lot_size) if qty > 0 and lot_size > 0 else 1,
        "unrealized": round((current_price - entry_price) * qty, 2),
        "entry_time": open_trade.get("timestamp"),
        "entry_order_id": open_trade.get("entry_order_id"),
        "entry_order_status": open_trade.get("entry_order_status"),
        "entry_order_response": open_trade.get("entry_order_response"),
        "super_order_id": open_trade.get("super_order_id"),
        "super_order_prices": open_trade.get("super_order_prices") or {},
        "broker_position_updated_at": open_trade.get("broker_position_updated_at") or open_trade.get("timestamp"),
        "strategy_mode": restored_risk["strategy_mode"],
        "sl_pct": restored_risk["sl_pct"],
        "tp_pct": restored_risk["tp_pct"],
        "trailing_sl_pct": restored_risk["trailing_sl_pct"],
        "trailing_activation_pct": restored_risk["trailing_activation_pct"],
        "pnl_source": "Restored from trade log",
    }
    try:
        refresh_open_position_risk_prices(
            bot_state["open_position"],
            restored_risk,
            bot_state["open_position"].get("current_price"),
        )
    except Exception:
        pass
    logger.info(
        "Restored open %s %s position from trade log entry id=%s.",
        bot_state["open_position"].get("option_type"),
        bot_state["open_position"].get("strike"),
        open_trade.get("id"),
    )

def restore_last_trade_exit_from_trades():
    exit_times = []
    for trade in trade_log:
        if not isinstance(trade, dict) or str(trade.get("type") or "").upper() != "EXIT":
            continue
        trade_ts = pd.to_datetime(trade.get("timestamp"), errors="coerce")
        if pd.notna(trade_ts):
            exit_time = trade_ts.to_pydatetime()
            if exit_time.tzinfo is not None:
                exit_time = exit_time.replace(tzinfo=None)
            exit_times.append(exit_time)
    if not exit_times:
        return
    latest_exit = max(exit_times)
    bot_state["last_trade_exit_at"] = latest_exit.isoformat(timespec="seconds")
    remaining = get_trade_cooldown_remaining_seconds()
    bot_state["cooldown_until"] = (
        datetime.datetime.now() + datetime.timedelta(seconds=remaining)
    ).isoformat(timespec="seconds") if remaining > 0 else None

def get_token_exp(token):
    try:
        payload = token.split('.')[1]
        payload += '=' * (-len(payload) % 4)  # pad for base64
        decoded = base64.urlsafe_b64decode(payload)
        data = json.loads(decoded)
        return data.get('exp')
    except Exception as e:
        logger.error(f"Error decoding token: {e}")
        return None

def get_token_iat(token):
    try:
        payload = token.split('.')[1]
        payload += '=' * (-len(payload) % 4)
        decoded = base64.urlsafe_b64decode(payload)
        data = json.loads(decoded)
        return data.get('iat')
    except Exception as e:
        logger.error(f"Error decoding token issued time: {e}")
        return None

def token_needs_renewal(access_token, buffer_seconds=TOKEN_RENEWAL_BUFFER_SECONDS):
    exp = get_token_exp(access_token)
    if not exp:
        return False
    return exp <= (time.time() + buffer_seconds)

def renew_dhan_access_token():
    global dhan, last_dhan_token_renewal_at, last_dhan_token_renewal_attempt_at
    client_id = str(config.get("dhan_client_id", "")).strip()
    access_token = str(config.get("dhan_access_token", "")).strip()
    if not client_id or not access_token:
        return None

    last_dhan_token_renewal_attempt_at = time.time()

    try:
        if DhanLogin is not None:
            response = DhanLogin(client_id).renew_token(access_token)
        else:
            logger.warning("DhanLogin is unavailable; falling back to the legacy RenewToken request.")
            response = requests.get(
                DHAN_RENEW_URL,
                headers={
                    "access-token": access_token,
                    "dhanClientId": client_id,
                },
                timeout=30,
            )
            response.raise_for_status()
            response = response.json()
    except Exception as e:
        logger.warning("Dhan token renewal failed: %s", e)
        return None

    if isinstance(response, str):
        new_token = response.strip()
    elif isinstance(response, dict):
        new_token = (
            response.get("token")
            or response.get("accessToken")
            or response.get("access_token")
            or ((response.get("data") or {}).get("accessToken") if isinstance(response.get("data"), dict) else None)
        )
    else:
        new_token = getattr(response, "accessToken", None) or getattr(response, "access_token", None)

    if not new_token:
        logger.warning("Dhan token renewal did not return a new access token: %s", response)
        return None

    config["dhan_access_token"] = new_token
    save_config()
    dhan = None
    last_dhan_token_renewal_at = time.time()
    logger.info(
        "Dhan access token renewed and saved to config at %s.",
        datetime.datetime.now().isoformat(timespec="seconds")
    )
    return new_token

def get_dhan():
    global dhan
    reload_config_if_changed()
    client_id = str(config.get("dhan_client_id", "")).strip()
    access_token = str(config.get("dhan_access_token", "")).strip()
    if not client_id or not access_token:
        return None

    refresh_interval = max(0, int(config.get("dhan_token_refresh_interval_seconds", 43200) or 0))
    last_refresh_event_at = max(last_dhan_token_renewal_at, last_dhan_token_renewal_attempt_at)
    should_force_refresh = (
        refresh_interval > 0 and
        last_refresh_event_at > 0.0 and
        (time.time() - last_refresh_event_at) >= refresh_interval
    )

    if should_force_refresh or token_needs_renewal(access_token):
        renewed_token = renew_dhan_access_token()
        if renewed_token:
            access_token = renewed_token
        elif exp := get_token_exp(access_token):
            if exp > time.time():
                logger.info("Continuing with existing Dhan token because renewal failed but the current token is still unexpired.")

    exp = get_token_exp(access_token)
    if exp and exp < time.time():
        logger.warning("Dhan access token expired and could not be renewed")
        return None

    if (
        dhan is None or
        str(getattr(dhan, "_client_id", "")) != str(client_id) or
        str(getattr(dhan, "_access_token", "")) != str(access_token)
    ):
        dhan_context = DhanContext(client_id, access_token)
        dhan = dhanhq(dhan_context)
        dhan._client_id = client_id
        dhan._access_token = access_token
    return dhan

def get_dhan_status():
    reload_config_if_changed()
    access_token = str(config.get("dhan_access_token", "")).strip()
    exp = get_token_exp(access_token) if access_token else None
    iat = get_token_iat(access_token) if access_token else None
    now = time.time()
    seconds_until_expiry = int(exp - now) if exp else None
    refresh_interval = max(0, int(config.get("dhan_token_refresh_interval_seconds", 43200) or 0))
    should_force_refresh = (
        refresh_interval > 0 and
        last_dhan_token_renewal_at > 0.0 and
        (now - last_dhan_token_renewal_at) >= refresh_interval
    )
    needs_renewal = token_needs_renewal(access_token) if access_token else False
    return {
        "has_token": bool(access_token),
        "client_id": str(config.get("dhan_client_id", "")).strip(),
        "generated_at": datetime.datetime.fromtimestamp(iat).isoformat() if iat else None,
        "expires_at": datetime.datetime.fromtimestamp(exp).isoformat() if exp else None,
        "seconds_until_expiry": seconds_until_expiry,
        "renewal_buffer_seconds": TOKEN_RENEWAL_BUFFER_SECONDS,
        "refresh_interval_seconds": refresh_interval,
        "last_renewal_at": (
            datetime.datetime.fromtimestamp(last_dhan_token_renewal_at).isoformat()
            if last_dhan_token_renewal_at > 0.0 else None
        ),
        "last_renewal_attempt_at": (
            datetime.datetime.fromtimestamp(last_dhan_token_renewal_attempt_at).isoformat()
            if last_dhan_token_renewal_attempt_at > 0.0 else None
        ),
        "should_force_refresh": should_force_refresh,
        "needs_renewal_now": needs_renewal,
    }

def start_bot(mode="paper"):
    if bot_state["running"]:
        return False
    reset_daily_metrics_if_due()
    bot_state["mode"] = mode
    bot_state["running"] = True
    bot_state["status"] = "starting"
    thread = threading.Thread(target=bot_loop, daemon=True)
    thread.start()

def build_live_market_snapshot_from_option_chain(response, expiry, timestamp=None, open_position=None):
    if not isinstance(response, dict) or response.get("status") != "success":
        raise RuntimeError(parse_dhan_error(response if isinstance(response, dict) else {}))
    payload = response.get("data", {})
    chain_data = payload.get("data", payload) if isinstance(payload, dict) else {}
    option_chain = chain_data.get("oc", {}) if isinstance(chain_data, dict) else {}
    nifty_price = safe_float(chain_data.get("last_price"))
    if nifty_price is None:
        raise RuntimeError("Could not read NIFTY last price from Dhan option chain.")

    atm_strike = get_atm_strike(nifty_price)
    contracts = {}

    def find_strike_node(strike):
        for raw_strike, node in option_chain.items():
            chain_strike = safe_float(raw_strike)
            if chain_strike is not None and int(round(chain_strike)) == int(round(strike)):
                return node if isinstance(node, dict) else None
        return None

    def add_leg(label, strike, option_type):
        node = find_strike_node(strike)
        if not node:
            logger.warning("Dhan option chain has no %s strike %s", label, strike)
            return
        leg = node.get(str(option_type).lower())
        if not isinstance(leg, dict):
            logger.warning("Dhan option chain has no %s leg for %s strike %s", option_type, label, strike)
            return
        sid = str(leg.get("security_id") or "").strip()
        price = safe_float(leg.get("last_price"))
        if not sid or sid == "0" or price is None:
            logger.warning("Dhan option chain returned invalid %s %s leg: %s", option_type, strike, leg)
            return
        contracts[sid] = {
            "label": label,
            "prefix": f"{label.lower()}_{str(option_type).lower()}",
            "symbol": f"NIFTY-{expiry.strftime('%b%Y')}-{int(round(strike))}-{option_type}",
            "security_id": sid,
            "strike": int(round(strike)),
            "option_type": option_type,
            "expiry": expiry.isoformat(),
            "price": round(price, 2),
        }

    for option_type in ("CE", "PE"):
        otm_direction = 1 if option_type == "CE" else -1
        itm_direction = -otm_direction
        add_leg("ATM", atm_strike, option_type)
        add_leg("1_ITM", atm_strike + (itm_direction * 50), option_type)
        add_leg("2_ITM", atm_strike + (itm_direction * 100), option_type)
        add_leg("1_OTM", atm_strike + (otm_direction * 50), option_type)

    open_position = open_position or {}
    open_sid = str(open_position.get("security_id") or "").strip()
    if open_sid and open_sid not in contracts:
        for raw_strike, node in option_chain.items():
            if not isinstance(node, dict):
                continue
            for leg_key, leg in node.items():
                if not isinstance(leg, dict) or str(leg.get("security_id") or "").strip() != open_sid:
                    continue
                price = safe_float(leg.get("last_price"))
                if price is None:
                    continue
                contracts[open_sid] = {
                    "label": "OPEN_POSITION",
                    "prefix": "open_position",
                    "symbol": f"NIFTY-{expiry.strftime('%b%Y')}-{int(round(safe_float(raw_strike, open_position.get('strike')) or open_position.get('strike')))}-{str(leg_key).upper()}",
                    "security_id": open_sid,
                    "strike": int(round(safe_float(raw_strike, open_position.get("strike")) or open_position.get("strike"))),
                    "option_type": str(leg_key).upper(),
                    "expiry": expiry.isoformat(),
                    "price": round(price, 2),
                }
                break
            if open_sid in contracts:
                break

    ts = timestamp or datetime.datetime.now()
    snapshot = {
        "timestamp": ts.isoformat(timespec="seconds"),
        "nifty_price": round(nifty_price, 2),
        "atm_strike": atm_strike,
        "expiry": expiry.isoformat(),
        "legs": contracts,
        "prices": {sid: info.get("price") for sid, info in contracts.items()},
        "source": "dhan_option_chain",
    }
    return snapshot

def extract_dhan_expiry_dates(response):
    if not isinstance(response, dict) or response.get("status") != "success":
        raise RuntimeError(parse_dhan_error(response if isinstance(response, dict) else {}))
    payload = response.get("data", {})
    values = payload.get("data", payload) if isinstance(payload, dict) else payload
    expiries = []
    for value in values if isinstance(values, list) else []:
        dt = pd.to_datetime(value, errors="coerce")
        if pd.notna(dt):
            expiries.append(dt.date())
    return sorted(set(expiries))

def get_next_nifty_expiries(trade_date=None, limit=10):
    trade_date = trade_date or datetime.date.today()
    limit = max(2, int(limit or 10))
    try:
        response = get_dhan().expiry_list(13, "IDX_I")
        expiries = [expiry for expiry in extract_dhan_expiry_dates(response) if expiry >= trade_date]
        if expiries:
            return expiries[:limit]
    except Exception as e:
        logger.warning("Dhan expiry_list unavailable, falling back to security master expiries: %s", e)

    options_df = get_nifty_option_master()
    if options_df.empty or "SEM_EXPIRY_DATE" not in options_df.columns:
        return []
    valid = options_df.loc[
        options_df["SEM_EXPIRY_DATE"].notna() &
        (options_df["SEM_EXPIRY_DATE"].dt.date >= trade_date)
    ]
    expiries = sorted(set(valid["SEM_EXPIRY_DATE"].dt.date.tolist()))
    return expiries[:limit]

def get_security_master_nifty_expiries(trade_date=None, limit=10):
    trade_date = trade_date or datetime.date.today()
    limit = max(2, int(limit or 10))
    options_df = get_nifty_option_master()
    if options_df.empty or "SEM_EXPIRY_DATE" not in options_df.columns:
        return []
    valid = options_df.loc[
        options_df["SEM_EXPIRY_DATE"].notna() &
        (options_df["SEM_EXPIRY_DATE"].dt.date >= trade_date)
    ]
    expiries = sorted(set(valid["SEM_EXPIRY_DATE"].dt.date.tolist()))
    return expiries[:limit]

def has_nifty_option_contracts_for_expiry(expiry_date):
    expiry_date = pd.to_datetime(expiry_date, errors="coerce")
    if pd.isna(expiry_date):
        return False
    options_df = get_nifty_option_master()
    if options_df.empty or "SEM_EXPIRY_DATE" not in options_df.columns:
        return False
    expiry_options = options_df.loc[
        options_df["SEM_EXPIRY_DATE"].notna() &
        (options_df["SEM_EXPIRY_DATE"].dt.date == expiry_date.date())
    ]
    option_types = set(expiry_options["SEM_OPTION_TYPE"].astype(str).str.upper().tolist())
    return "CE" in option_types and "PE" in option_types

def get_live_nifty_expiry(trade_date=None):
    global latest_live_expiry
    trade_date = trade_date or datetime.date.today()
    try:
        expiries = get_next_nifty_expiries(trade_date, limit=2)
        if expiries:
            latest_live_expiry = expiries[0]
            return latest_live_expiry
    except Exception as e:
        logger.warning("Dhan expiry_list unavailable, falling back to security master expiry: %s", e)
    expiry = get_nearest_nifty_expiry(trade_date)
    latest_live_expiry = expiry
    return expiry

def get_configured_nifty_expiry(trade_date=None):
    trade_date = trade_date or datetime.date.today()
    selected = pd.to_datetime(config.get("selected_expiry"), errors="coerce")
    if pd.notna(selected):
        selected_date = selected.date()
        if selected_date >= trade_date:
            return selected_date
    return get_live_nifty_expiry(trade_date)

def get_contract_from_live_snapshot(strike, option_type, snapshot=None):
    snapshot = snapshot or latest_live_market_snapshot
    if not isinstance(snapshot, dict):
        return None, None
    wanted_strike = int(round(safe_float(strike, 0) or 0))
    wanted_type = str(option_type or "").upper()
    for info in (snapshot.get("legs") or {}).values():
        if not isinstance(info, dict):
            continue
        leg_strike = int(round(safe_float(info.get("strike"), 0) or 0))
        leg_type = str(info.get("option_type") or "").upper()
        price = safe_float(info.get("price"))
        if leg_strike == wanted_strike and leg_type == wanted_type and price is not None:
            expiry = pd.to_datetime(info.get("expiry"), errors="coerce")
            contract = {
                "SEM_SMST_SECURITY_ID": str(info.get("security_id")),
                "SEM_TRADING_SYMBOL": info.get("symbol"),
                "SEM_STRIKE_PRICE": leg_strike,
                "SEM_OPTION_TYPE": leg_type,
                "SEM_EXPIRY_DATE": expiry if pd.notna(expiry) else pd.Timestamp(datetime.date.today()),
            }
            return contract, round(price, 2)
    return None, None

def option_chain_collector_loop(interval_seconds=5):
    """Continuously fetch option chain for the configured NIFTY expiry and store JSON+CSV."""
    logger.info("Option-chain collector started with %s second interval", interval_seconds)
    while True:
        try:
            dhan_client = get_dhan()
            if not dhan_client:
                logger.warning("Option-chain collector: Dhan client not configured")
                time.sleep(interval_seconds)
                continue

            reload_config_if_changed()
            today = datetime.date.today()
            expiry = get_configured_nifty_expiry(today)
            if expiry is None:
                logger.warning("Option-chain collector: No configured expiry found")
                time.sleep(interval_seconds)
                continue

            expiry_str = expiry.isoformat()
            # attempt fetch with small retry
            try:
                resp = dhan_client.option_chain(
                    under_security_id=13,
                    under_exchange_segment="IDX_I",
                    expiry=expiry_str,
                )
            except Exception as e:
                logger.exception("Option-chain fetch failed: %s", e)
                time.sleep(interval_seconds)
                continue

            fetched_at = datetime.datetime.now()
            try:
                snapshot = build_live_market_snapshot_from_option_chain(resp, expiry, fetched_at, bot_state.get("open_position"))
                global latest_live_market_snapshot, latest_live_market_snapshot_at
                latest_live_market_snapshot = snapshot
                latest_live_market_snapshot_at = snapshot["timestamp"]
                bot_state["market_snapshot"] = snapshot
                bot_state["market_snapshot_updated_at"] = snapshot["timestamp"]
                bot_state["last_live_price_update"] = snapshot["timestamp"]
                bot_state["nifty_price"] = snapshot["nifty_price"]
                update_open_position_from_snapshot(snapshot, fetched_at)
                persist_live_market_snapshot(snapshot)
                clear_market_data_stale_flag()
            except Exception as e:
                flag_market_data_stale(f"Dhan live option refresh failed: {e}")
                logger.warning("Could not persist compact live option-chain snapshot: %s", e)
                time.sleep(interval_seconds)
                continue

            ts = fetched_at.strftime("%Y%m%d_%H%M%S")
            outdir = os.path.join(DHAN_OPTIONS_DIR, "chains")
            os.makedirs(outdir, exist_ok=True)
            json_path = os.path.join(outdir, f"option_chain_{expiry_str}_{ts}.json")
            try:
                with open(json_path, "w", encoding="utf8") as fh:
                    json.dump(resp, fh, ensure_ascii=False)
                logger.info("Saved option chain JSON %s", json_path)
            except Exception:
                logger.exception("Failed saving option chain JSON")

            # try to normalize to CSV if possible
            try:
                df = pd.json_normalize(resp)
                csv_path = os.path.join(outdir, f"option_chain_{expiry_str}_{ts}.csv")
                df.to_csv(csv_path, index=False)
                logger.info("Saved option chain CSV %s rows=%d", csv_path, len(df))
            except Exception:
                logger.exception("Failed to convert option chain to CSV")

        except Exception as e:
            logger.exception("Option-chain collector loop error: %s", e)
        time.sleep(interval_seconds)


def start_option_chain_collector():
    global option_chain_collector_started
    if option_chain_collector_started:
        logger.info("Option-chain collector already started")
        return False
    option_chain_collector_started = True
    thread = threading.Thread(target=option_chain_collector_loop, daemon=True)
    thread.start()
    logger.info("Bot started in %s mode", bot_state["mode"])
    return True

def auto_start_bot_at_configured_time():
    if not config.get("auto_start_bot_on_launch", True):
        return

    mode = str(config.get("auto_start_mode", "paper")).strip() or "paper"
    start_at = str(config.get("auto_start_time", "09:15")).strip() or "09:15"

    try:
        hour, minute = map(int, start_at.split(":"))
    except Exception:
        logger.warning("Invalid auto_start_time '%s'; starting bot immediately.", start_at)
        start_bot(mode=mode)
        return

    now = datetime.datetime.now()
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)

    if now >= target:
        logger.info("Auto-start time %s has already passed; starting bot now.", start_at)
        start_bot(mode=mode)
        return

    delay_seconds = max(0, int((target - now).total_seconds()))

    def delayed_start():
        logger.info("Auto-starting bot in %s mode at %s.", mode, start_at)
        start_bot(mode=mode)

    timer = threading.Timer(delay_seconds, delayed_start)
    timer.daemon = True
    timer.start()
    logger.info("Scheduled bot auto-start in %s mode for %s.", mode, start_at)

def dhan_token_renewer_loop():
    while True:
        try:
            reload_config_if_changed()
            client_id = str(config.get("dhan_client_id", "")).strip()
            access_token = str(config.get("dhan_access_token", "")).strip()
            refresh_interval = max(0, int(config.get("dhan_token_refresh_interval_seconds", 43200) or 0))
            if client_id and access_token and refresh_interval > 0:
                last_refresh_event_at = max(last_dhan_token_renewal_at, last_dhan_token_renewal_attempt_at)
                if last_refresh_event_at > 0.0 and (time.time() - last_refresh_event_at) >= refresh_interval:
                    logger.info("Dhan token renewer interval reached; attempting renewal.")
                    renew_dhan_access_token()
        except Exception as e:
            logger.warning("Dhan token renewer loop error: %s", e)
        time.sleep(5)

def daily_reset_loop():
    while True:
        try:
            reset_daily_metrics_if_due()
        except Exception as e:
            logger.warning("Daily reset loop error: %s", e)
        time.sleep(30)

def start_dhan_token_renewer():
    thread = threading.Thread(target=dhan_token_renewer_loop, daemon=True)
    thread.start()

def start_daily_reset_scheduler():
    thread = threading.Thread(target=daily_reset_loop, daemon=True)
    thread.start()

def save_trades():
    os.makedirs(LOGS_DIR, exist_ok=True)
    rows = [t for t in trade_log if isinstance(t, dict)]
    if not rows:
        with open(TRADE_CSV_FILE, "w", newline="", encoding="utf-8") as f:
            f.write("")
        return
    fieldnames = []
    seen = set()
    preferred = [
        "id",
        "timestamp",
        "type",
        "mode",
        "option_type",
        "strike",
        "entry_price",
        "exit_price",
        "qty",
        "pnl",
        "reason",
    ]
    for name in preferred:
        if any(name in row for row in rows) and name not in seen:
            fieldnames.append(name)
            seen.add(name)
    for row in rows:
        for key in row.keys():
            if key not in seen:
                fieldnames.append(key)
                seen.add(key)

    with open(TRADE_CSV_FILE, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows[:500]:
            writer.writerow({key: _trade_cell_to_text(row.get(key)) for key in fieldnames})

def append_csv_rows(path, rows, fieldnames):
    if not rows:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    file_exists = os.path.exists(path) and os.path.getsize(path) > 0
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        for row in rows:
            writer.writerow({key: _trade_cell_to_text(row.get(key)) for key in fieldnames})

def floor_timestamp_to_interval(timestamp, interval_minutes):
    ts = pd.to_datetime(timestamp, errors="coerce")
    if pd.isna(ts):
        ts = pd.Timestamp.now()
    minute = (int(ts.minute) // interval_minutes) * interval_minutes
    return ts.replace(minute=minute, second=0, microsecond=0)

def update_live_option_candle_file(path, tick_rows, interval_minutes):
    valid_ticks = [row for row in tick_rows if safe_float(row.get("current_price")) is not None]
    if not valid_ticks:
        return

    new_rows = []
    for row in valid_ticks:
        candle_ts = floor_timestamp_to_interval(row.get("timestamp"), interval_minutes)
        new_rows.append({
            "timestamp": candle_ts.strftime("%Y-%m-%d %H:%M:%S"),
            "date": candle_ts.date().isoformat(),
            "time": candle_ts.strftime("%H:%M:%S"),
            "interval_minutes": interval_minutes,
            "label": row.get("label"),
            "option_type": row.get("option_type"),
            "strike": row.get("strike"),
            "security_id": row.get("security_id"),
            "trading_symbol": row.get("trading_symbol"),
            "expiry": row.get("expiry"),
            "open": safe_float(row.get("current_price")),
            "high": safe_float(row.get("current_price")),
            "low": safe_float(row.get("current_price")),
            "close": safe_float(row.get("current_price")),
            "ticks": 1,
            "nifty_price": row.get("nifty_price"),
            "atm_strike": row.get("atm_strike"),
        })

    with live_data_lock:
        if os.path.exists(path) and os.path.getsize(path) > 0:
            frame = pd.read_csv(path)
        else:
            frame = pd.DataFrame()
        combined = pd.concat([frame, pd.DataFrame(new_rows)], ignore_index=True)
        if combined.empty:
            return
        combined["current_sort"] = pd.to_datetime(combined["timestamp"], errors="coerce")
        combined["open"] = pd.to_numeric(combined["open"], errors="coerce")
        combined["high"] = pd.to_numeric(combined["high"], errors="coerce")
        combined["low"] = pd.to_numeric(combined["low"], errors="coerce")
        combined["close"] = pd.to_numeric(combined["close"], errors="coerce")
        combined["ticks"] = pd.to_numeric(combined["ticks"], errors="coerce").fillna(1).astype(int)
        grouped = (
            combined
            .sort_values("current_sort")
            .groupby(["timestamp", "label", "option_type", "strike", "security_id"], as_index=False)
            .agg({
                "date": "last",
                "time": "last",
                "interval_minutes": "last",
                "trading_symbol": "last",
                "expiry": "last",
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "ticks": "sum",
                "nifty_price": "last",
                "atm_strike": "last",
                "current_sort": "last",
            })
            .sort_values(["current_sort", "label", "option_type"])
        )
        grouped = grouped.drop(columns=["current_sort"])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        grouped.to_csv(path, index=False)

def parse_iso_date(value, fallback=None):
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if not value:
        return fallback
    return datetime.datetime.strptime(str(value), "%Y-%m-%d").date()

def fetch_and_store_nifty_history(start_date, end_date):
    if yf is None:
        raise RuntimeError("yfinance is not installed in the active Python environment.")

    ticker = yf.Ticker("^NSEI")
    hist = ticker.history(
        start=start_date.isoformat(),
        end=(end_date + datetime.timedelta(days=1)).isoformat(),
        interval="1d",
        auto_adjust=False
    )

    if hist.empty:
        raise RuntimeError("No historical NIFTY data returned by Yahoo Finance.")

    hist = hist.reset_index()
    if "Date" not in hist.columns:
        hist.rename(columns={hist.columns[0]: "Date"}, inplace=True)

    hist["Date"] = pd.to_datetime(hist["Date"]).dt.strftime("%Y-%m-%d")
    keep_cols = [col for col in ["Date", "Open", "High", "Low", "Close", "Volume"] if col in hist.columns]
    hist = hist[keep_cols].dropna(subset=["Open", "High", "Low", "Close"])

    os.makedirs("data", exist_ok=True)
    hist.to_csv(HISTORICAL_DATA_FILE, index=False)
    return hist

def load_cached_nifty_history():
    if not os.path.exists(HISTORICAL_DATA_FILE):
        return None

    hist = pd.read_csv(HISTORICAL_DATA_FILE)
    required = {"Date", "Open", "High", "Low", "Close"}
    if hist.empty or not required.issubset(hist.columns):
        return None

    hist["Date"] = pd.to_datetime(hist["Date"])
    hist = hist.sort_values("Date").reset_index(drop=True)
    return hist

def get_nifty_history(start_date, end_date, min_years=2):
    today = datetime.date.today()
    cache_start = min(start_date, today - datetime.timedelta(days=365 * min_years))
    cache_end = max(end_date, today)
    hist = load_cached_nifty_history()

    needs_refresh = hist is None
    if hist is not None:
        cached_start = hist["Date"].min().date()
        cached_end = hist["Date"].max().date()
        file_mtime = datetime.date.fromtimestamp(os.path.getmtime(HISTORICAL_DATA_FILE))
        needs_refresh = (
            cached_start > cache_start or
            cached_end < end_date or
            file_mtime < today
        )

    if needs_refresh:
        hist = fetch_and_store_nifty_history(cache_start, cache_end)
        hist["Date"] = pd.to_datetime(hist["Date"])
        hist = hist.sort_values("Date").reset_index(drop=True)

    mask = (hist["Date"].dt.date >= start_date) & (hist["Date"].dt.date <= end_date)
    return hist.loc[mask].reset_index(drop=True)

def prefetch_nifty_history():
    try:
        today = datetime.date.today()
        start_date = today - datetime.timedelta(days=365 * 2)
        hist = get_nifty_history(start_date, today, min_years=2)
        logger.info(
            "Cached %s NIFTY daily candles to %s",
            len(hist),
            os.path.abspath(HISTORICAL_DATA_FILE)
        )
    except Exception as e:
        logger.warning("Could not prefetch NIFTY history on startup: %s", e)

def prefetch_intraday_spot_history():
    try:
        spot_df = fetch_yahoo_nifty_intraday_df(period="5d", interval="5m")
        atm_df = build_atm_spot_frame(spot_df)
        save_market_data_csv(DHAN_SPOT_5M_FILE, spot_df)
        save_market_data_csv(ATM_SPOT_5M_FILE, atm_df)
        save_market_data_csv(DATA_SPOT_5M_FILE, spot_df)
        save_market_data_csv(DATA_ATM_5M_FILE, atm_df)
        logger.info(
            "Cached %s NIFTY 5-minute spot candles to %s",
            len(spot_df),
            os.path.abspath(DATA_SPOT_5M_FILE)
        )
    except Exception as e:
        logger.warning("Could not prefetch NIFTY 5-minute spot history on startup: %s", e)

def prefetch_dhan_option_master():
    try:
        option_df = get_nifty_option_master()
        logger.info(
            "Cached %s NIFTY option contracts from Dhan security master",
            len(option_df),
        )
    except Exception as e:
        logger.warning("Could not prefetch Dhan option master on startup: %s", e)

def safe_float(value, default=None):
    try:
        if pd.isna(value):
            return default
        return float(value)
    except Exception:
        return default

def first_safe_float(data, *keys, default=None):
    if not isinstance(data, dict):
        return default
    for key in keys:
        value = safe_float(data.get(key))
        if value is not None:
            return value
    return default

def parse_dhan_error(response):
    if not isinstance(response, dict):
        return str(response)

    remarks = response.get("remarks")
    if isinstance(remarks, dict):
        parts = [
            str(remarks.get("error_code") or "").strip(),
            str(remarks.get("error_type") or "").strip(),
            str(remarks.get("error_message") or "").strip(),
        ]
        msg = " | ".join([p for p in parts if p])
        if msg:
            return msg
    elif remarks:
        return str(remarks)

    data = response.get("data")
    if isinstance(data, dict):
        nested = data.get("data")
        if isinstance(nested, dict):
            if "805" in nested:
                return f"805 | Rate limit | {nested['805']}"
            for key, value in nested.items():
                if isinstance(value, str) and value.strip():
                    return f"{key} | {value}"
        status = data.get("status")
        if status and status != "success":
            return str(status)
    elif isinstance(data, str) and data.strip():
        return data.strip()

    return "Dhan request failed; check Data API subscription/trading API access."

def sanitize_filename(value):
    return "".join(ch if ch.isalnum() else "_" for ch in str(value)).strip("_")

def ensure_dhan_security_master(force_refresh=False):
    global security_master_df, option_master_df, option_contract_index, nearest_expiry_cache
    if security_master_df is not None and not force_refresh:
        return security_master_df

    os.makedirs(DHAN_DATA_DIR, exist_ok=True)
    if force_refresh or not os.path.exists(DHAN_SECURITY_MASTER_FILE):
        dhan_client = get_dhan()
        if not dhan_client:
            raise RuntimeError("Dhan credentials are not configured.")
        df = dhan_client.fetch_security_list(mode="compact", filename=DHAN_SECURITY_MASTER_FILE)
        if df is None or df.empty:
            raise RuntimeError("Could not download Dhan security master.")

    security_master_df = pd.read_csv(
        DHAN_SECURITY_MASTER_FILE,
        engine="python",
        on_bad_lines="skip",
    )
    if "SEM_EXPIRY_DATE" in security_master_df.columns:
        security_master_df["SEM_EXPIRY_DATE"] = pd.to_datetime(
            security_master_df["SEM_EXPIRY_DATE"], errors="coerce"
        )
    option_master_df = None
    option_contract_index = {}
    nearest_expiry_cache = {}
    return security_master_df

def get_nifty_option_master():
    global option_master_df, option_contract_index
    if option_master_df is not None:
        return option_master_df

    df = ensure_dhan_security_master()
    mask = (
        df["SEM_EXM_EXCH_ID"].astype(str).eq("NSE") &
        df["SEM_INSTRUMENT_NAME"].astype(str).eq("OPTIDX") &
        df["SEM_TRADING_SYMBOL"].astype(str).str.startswith("NIFTY-", na=False)
    )
    option_master_df = df.loc[mask].copy()
    option_contract_index = {}
    if not option_master_df.empty and "SEM_EXPIRY_DATE" in option_master_df.columns and "SEM_STRIKE_PRICE" in option_master_df.columns:
        for _, row in option_master_df.iterrows():
            expiry = row.get("SEM_EXPIRY_DATE")
            strike = safe_float(row.get("SEM_STRIKE_PRICE"))
            option_type = str(row.get("SEM_OPTION_TYPE") or "").upper()
            if pd.isna(expiry) or strike is None or not option_type:
                continue
            key = (expiry.date(), int(round(strike)), option_type)
            if key not in option_contract_index:
                option_contract_index[key] = row.to_dict()
    return option_master_df

def get_nearest_nifty_expiry(trade_date):
    global nearest_expiry_cache
    cache_key = trade_date.isoformat()
    if cache_key in nearest_expiry_cache:
        return nearest_expiry_cache[cache_key]

    options_df = get_nifty_option_master()
    valid = options_df.loc[
        options_df["SEM_EXPIRY_DATE"].notna() &
        (options_df["SEM_EXPIRY_DATE"].dt.date >= trade_date)
    ]
    expiry = None if valid.empty else valid["SEM_EXPIRY_DATE"].dt.date.min()
    nearest_expiry_cache[cache_key] = expiry
    return expiry

def lookup_nifty_option_contract(trade_date, strike, option_type, expiry_date=None):
    strike_value = safe_float(strike)
    if strike_value is None:
        return None

    normalized_type = str(option_type or "").strip().upper()
    expiry_date = expiry_date or get_configured_nifty_expiry(trade_date)
    if expiry_date is None:
        return None
    expiry_date = pd.to_datetime(expiry_date, errors="coerce")
    if pd.isna(expiry_date):
        return None
    expiry_date = expiry_date.date()

    key = (expiry_date, int(round(strike_value)), normalized_type)
    contract = option_contract_index.get(key)
    if contract is None:
        try:
            ensure_dhan_security_master(force_refresh=True)
            get_nifty_option_master()
            contract = option_contract_index.get(key)
        except Exception as e:
            logger.warning("Could not refresh Dhan security master after contract miss: %s", e)
    return dict(contract) if contract else None

def normalize_dhan_candles(response):
    if response.get("status") != "success":
        raise RuntimeError(response.get("remarks") or response.get("data") or "Dhan data request failed.")

    payload = response.get("data", {})
    if isinstance(payload, dict) and "data" in payload and isinstance(payload["data"], (dict, list)):
        payload = payload["data"]

    if isinstance(payload, list):
        frame = pd.DataFrame(payload)
    elif isinstance(payload, dict):
        keys = {str(k).lower(): k for k in payload.keys()}
        time_key = next((keys[k] for k in ["start_time", "starttime", "timestamp", "time", "datetime", "date"] if k in keys), None)
        open_key = next((keys[k] for k in ["open", "o"] if k in keys), None)
        high_key = next((keys[k] for k in ["high", "h"] if k in keys), None)
        low_key = next((keys[k] for k in ["low", "l"] if k in keys), None)
        close_key = next((keys[k] for k in ["close", "c"] if k in keys), None)
        volume_key = next((keys[k] for k in ["volume", "v"] if k in keys), None)
        if not all([time_key, open_key, high_key, low_key, close_key]):
            raise RuntimeError(f"Unexpected Dhan candle payload keys: {list(payload.keys())}")
        frame = pd.DataFrame({
            "timestamp": payload[time_key],
            "open": payload[open_key],
            "high": payload[high_key],
            "low": payload[low_key],
            "close": payload[close_key],
            "volume": payload.get(volume_key, [0] * len(payload[time_key])) if volume_key else [0] * len(payload[time_key]),
        })
    else:
        raise RuntimeError("Unexpected Dhan candle payload format.")

    rename_map = {}
    for col in frame.columns:
        lower = str(col).lower()
        if lower in ["start_time", "starttime", "timestamp", "time", "datetime", "date"]:
            rename_map[col] = "timestamp"
        elif lower in ["open", "o"]:
            rename_map[col] = "open"
        elif lower in ["high", "h"]:
            rename_map[col] = "high"
        elif lower in ["low", "l"]:
            rename_map[col] = "low"
        elif lower in ["close", "c"]:
            rename_map[col] = "close"
        elif lower in ["volume", "v"]:
            rename_map[col] = "volume"
    frame = frame.rename(columns=rename_map)
    frame = frame[[c for c in ["timestamp", "open", "high", "low", "close", "volume"] if c in frame.columns]].copy()

    numeric_ts = pd.to_numeric(frame["timestamp"], errors="coerce")
    if numeric_ts.notna().all():
        unit = "ms" if numeric_ts.abs().max() > 10**11 else "s"
        frame["timestamp"] = pd.to_datetime(numeric_ts, unit=unit, utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    else:
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")

    for col in ["open", "high", "low", "close", "volume"]:
        if col in frame.columns:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")

    frame = frame.dropna(subset=["timestamp", "open", "high", "low", "close"]).sort_values("timestamp").drop_duplicates(subset=["timestamp"])
    return frame.reset_index(drop=True)

def save_market_data_csv(path, frame):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        existing = pd.read_csv(path)
        if "timestamp" in existing.columns:
            existing["timestamp"] = pd.to_datetime(existing["timestamp"], errors="coerce")
        frame = pd.concat([existing, frame], ignore_index=True)
    frame = frame.dropna(subset=["timestamp"]).sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last")
    frame.to_csv(path, index=False)
    return frame.reset_index(drop=True)

def fetch_yahoo_nifty_intraday_df(period="5d", interval="5m"):
    if yf is None:
        raise RuntimeError("yfinance is not installed in the active Python environment.")

    frame = yf.download(
        "^NSEI",
        period=period,
        interval=interval,
        auto_adjust=False,
        progress=False,
        threads=False,
    )
    if frame is None or frame.empty:
        raise RuntimeError("Yahoo Finance did not return intraday NIFTY data.")

    frame = frame.reset_index()
    if isinstance(frame.columns, pd.MultiIndex):
        frame.columns = [c[0] if isinstance(c, tuple) else c for c in frame.columns]

    time_col = "Datetime" if "Datetime" in frame.columns else "Date"
    frame = frame.rename(
        columns={
            time_col: "timestamp",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Volume": "volume",
        }
    )
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce", utc=True).dt.tz_convert("Asia/Kolkata").dt.tz_localize(None)
    for col in ["open", "high", "low", "close", "volume"]:
        if col in frame.columns:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame = frame.dropna(subset=["timestamp", "open", "high", "low", "close"]).sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last")
    return frame[["timestamp", "open", "high", "low", "close", "volume"]].reset_index(drop=True)

def build_atm_spot_frame(spot_df):
    frame = spot_df.copy()
    frame["atm_strike"] = frame["close"].apply(get_atm_strike)
    return frame

def fetch_dhan_intraday_df(security_id, exchange_segment, instrument_type, from_date, to_date, interval=5):
    dhan_client = get_dhan()
    if not dhan_client:
        raise RuntimeError("Dhan credentials are not configured.")
    try:
        response = dhan_client.intraday_minute_data(
            str(security_id),
            exchange_segment,
            instrument_type,
            from_date.isoformat(),
            to_date.isoformat(),
            interval=interval,
        )
        return normalize_dhan_candles(response)
    except Exception as e:
        logger.exception("Dhan intraday request failed for security %s interval %s: %s", security_id, interval, e)
        raise

def contract_archive_path(contract):
    expiry = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).strftime("%Y%m%d")
    symbol = sanitize_filename(contract["SEM_TRADING_SYMBOL"])
    return os.path.join(DHAN_OPTIONS_DIR, f"{contract['SEM_SMST_SECURITY_ID']}_{symbol}_{expiry}_5m.csv")

def fetch_and_store_contract_history(contract, from_date, to_date):
    max_retries = 3
    delay = 1.0
    last_exc = None
    for attempt in range(1, max_retries + 1):
        try:
            frame = fetch_dhan_intraday_df(
                contract["SEM_SMST_SECURITY_ID"],
                "NSE_FNO",
                "OPTIDX",
                from_date,
                to_date,
                interval=5,
            )
            path = contract_archive_path(contract)
            save_market_data_csv(path, frame)
            logger.info("Fetched contract %s (%s) rows=%d saved=%s attempt=%d",
                        contract.get("SEM_SMST_SECURITY_ID"), contract.get("SEM_TRADING_SYMBOL"), len(frame), path, attempt)
            return path, frame
        except Exception as e:
            last_exc = e
            logger.warning("Attempt %d/%d failed fetching contract %s (%s): %s", attempt, max_retries, contract.get("SEM_SMST_SECURITY_ID"), contract.get("SEM_TRADING_SYMBOL"), repr(e))
            time.sleep(delay)
            delay = min(delay * 2, 10)
    logger.error("All %d attempts failed for contract %s (%s): %s", max_retries, contract.get("SEM_SMST_SECURITY_ID"), contract.get("SEM_TRADING_SYMBOL"), repr(last_exc))
    raise last_exc

def update_dhan_option_data():
    today = datetime.date.today()
    from_date = today - datetime.timedelta(days=5)
    collector_state["last_run"] = datetime.datetime.now().isoformat()

    spot_df = fetch_dhan_intraday_df("13", "IDX_I", "INDEX", from_date, today, interval=5)
    atm_df = build_atm_spot_frame(spot_df)
    save_market_data_csv(DHAN_SPOT_5M_FILE, spot_df)
    save_market_data_csv(ATM_SPOT_5M_FILE, atm_df)
    save_market_data_csv(DATA_SPOT_5M_FILE, spot_df)
    save_market_data_csv(DATA_ATM_5M_FILE, atm_df)
    expiry_date = get_nearest_nifty_expiry(today)
    if expiry_date is None:
        raise RuntimeError("No upcoming NIFTY expiry found in Dhan security master.")

    contracts = []
    atm_strikes = sorted({int(x) for x in atm_df["atm_strike"].dropna().tolist()})
    for atm_strike in atm_strikes:
        for option_type in ["CE", "PE"]:
            contract = lookup_nifty_option_contract(today, atm_strike, option_type)
            if contract is None:
                logger.warning("Could not map ATM %s contract for strike %s", option_type, atm_strike)
                continue
            try:
                path, frame = fetch_and_store_contract_history(contract, from_date, today)
                contracts.append({
                    "option_type": option_type,
                    "strike": int(float(contract["SEM_STRIKE_PRICE"])),
                    "security_id": str(contract["SEM_SMST_SECURITY_ID"]),
                    "expiry": pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat(),
                    "file": path,
                    "rows": len(frame),
                })
                time.sleep(1.5)
            except Exception as e:
                logger.warning("Could not fetch %s %s history: %s", atm_strike, option_type, e)
                if "Rate_Limit" in str(e) or "DH-904" in str(e):
                    time.sleep(10)

    latest_spot = safe_float(spot_df.iloc[-1]["close"])
    atm_strike = get_atm_strike(latest_spot)

    collector_state.update({
        "last_success": datetime.datetime.now().isoformat(),
        "last_error": None,
        "source": "dhan",
        "current_atm_strike": atm_strike,
        "current_expiry": expiry_date.isoformat(),
        "contracts": contracts,
    })

def update_yahoo_spot_data():
    collector_state["last_run"] = datetime.datetime.now().isoformat()
    spot_df = fetch_yahoo_nifty_intraday_df(period="5d", interval="5m")
    atm_df = build_atm_spot_frame(spot_df)
    save_market_data_csv(DHAN_SPOT_5M_FILE, spot_df)
    save_market_data_csv(ATM_SPOT_5M_FILE, atm_df)
    save_market_data_csv(DATA_SPOT_5M_FILE, spot_df)
    save_market_data_csv(DATA_ATM_5M_FILE, atm_df)
    latest_spot = safe_float(spot_df.iloc[-1]["close"])
    collector_state.update({
        "last_success": datetime.datetime.now().isoformat(),
        "last_error": None,
        "source": "yahoo",
        "current_atm_strike": get_atm_strike(latest_spot) if latest_spot is not None else None,
        "current_expiry": None,
        "contracts": [],
    })

def seconds_until_next_interval_bar(interval_minutes=5):
    now = datetime.datetime.now()
    interval = max(1, int(interval_minutes or 5))
    next_minute = ((now.minute // interval) + 1) * interval
    next_run = now.replace(second=5, microsecond=0)
    if next_minute >= 60:
        next_hour = now.replace(minute=0, second=5, microsecond=0) + datetime.timedelta(hours=1)
        extra_minutes = next_minute - 60
        next_run = next_hour + datetime.timedelta(minutes=extra_minutes)
    else:
        next_run = next_run.replace(minute=next_minute)
    return max(15, int((next_run - now).total_seconds()))

def dhan_data_collector_loop():
    collector_state["running"] = True
    while True:
        try:
            update_dhan_option_data()
        except Exception as e:
            collector_state["last_error"] = str(e)
            logger.warning("Dhan collector skipped: %s", e)
            try:
                update_yahoo_spot_data()
                logger.info("Yahoo fallback collector saved NIFTY 5-minute spot and ATM data")
            except Exception as yahoo_error:
                collector_state["last_error"] = f"Dhan: {e} | Yahoo: {yahoo_error}"
                logger.warning("Yahoo fallback collector skipped: %s", yahoo_error)
        time.sleep(seconds_until_next_interval_bar(5))

def start_dhan_data_collector():
    if collector_state["running"]:
        return
    thread = threading.Thread(target=dhan_data_collector_loop, daemon=True)
    thread.start()

def live_price_collector_loop():
    logger.info("Live Dhan option price collector started with %s second interval", get_live_price_poll_interval_seconds())
    while True:
        interval = get_live_price_poll_interval_seconds()
        try:
            snapshot = get_live_market_snapshot(force=True)
            if snapshot:
                bot_state["market_snapshot"] = snapshot
                bot_state["market_snapshot_updated_at"] = snapshot.get("timestamp")
                live_nifty = safe_float(snapshot.get("nifty_price"))
                if live_nifty is not None:
                    bot_state["nifty_price"] = live_nifty
                refresh_live_open_position_prices(force=False)
        except Exception as e:
            flag_market_data_stale(f"Dhan live option refresh failed: {e}")
            logger.warning("Live Dhan option price collector skipped: %s", e)
        time.sleep(interval)

def start_live_price_collector():
    global live_price_collector_started
    if live_price_collector_started:
        logger.info("Live Dhan option price collector already started")
        return False
    live_price_collector_started = True
    thread = threading.Thread(target=live_price_collector_loop, daemon=True)
    thread.start()
    return True

# ─────────────────────────────────────────
# Market rules
# ─────────────────────────────────────────
def is_market_hours():
    now = datetime.datetime.now()
    t = now.time()
    open_t  = datetime.time(9, 15)
    close_t = datetime.time(15, 30)
    return open_t <= t <= close_t and now.weekday() < 5

def is_expiry_day():
    """NIFTY weekly expiry is every Tuesday (weekday=1). 
    Updated from Thursday as requested."""
    return datetime.datetime.now().weekday() == 1   # Tuesday

def get_blocked_reason():
    now = datetime.datetime.now()
    t   = now.time()
    cfg_force = config.get("force_exit", "15:15")
    fh, fm = map(int, cfg_force.split(":"))
    force_t = datetime.time(fh, fm)

    if now.weekday() >= 5:
        return "Weekend — market closed"

    if is_expiry_day() and t >= datetime.time(15, 0):
        return "Expiry day (Tuesday) — no new trades after 3:00 PM"

    entry_end = config.get("entry_end", "15:00")
    eh, em = map(int, entry_end.split(":"))
    end_t = datetime.time(eh, em)
    if t >= end_t:
        return f"Past entry window ({entry_end})"

    entry_start = config.get("entry_start", "09:30")
    sh, sm = map(int, entry_start.split(":"))
    start_t = datetime.time(sh, sm)
    if t < start_t:
        return f"Before entry window ({entry_start})"

    if t < datetime.time(9, 15):
        return "Market not open yet (9:15 AM)"

    mdl_pct = config.get("max_daily_loss_pct", 10)
    start_of_day_capital = round(
        bot_state.get("portfolio", config.get("initial_capital", 10000)) - bot_state.get("today_pnl", 0.0),
        2,
    )
    mdl_amount = calculate_daily_loss_limit_amount(start_of_day_capital, mdl_pct)
    if bot_state.get("today_pnl", 0.0) <= -mdl_amount:
        return f"Daily loss limit reached. Trading stopped for today. Max daily loss {mdl_pct}% (INR {mdl_amount:,.2f}) reached"

    cooldown_remaining = get_trade_cooldown_remaining_seconds(now)
    if cooldown_remaining > 0:
        bot_state["cooldown_until"] = (
            now + datetime.timedelta(seconds=cooldown_remaining)
        ).isoformat(timespec="seconds")
        return f"Trade cooldown active ({cooldown_remaining}s remaining)"
    bot_state["cooldown_until"] = None

    return None

def get_scalping_cooldown_seconds():
    if str(config.get("strategy_mode", "scalping") or "scalping").strip().lower() != "scalping":
        return 0
    return max(0, int(safe_float(config.get("scalping_cooldown_seconds"), 120) or 0))

def mark_trade_exit_cooldown(exit_time=None):
    exit_time = exit_time or datetime.datetime.now()
    cooldown_seconds = get_scalping_cooldown_seconds()
    bot_state["last_trade_exit_at"] = exit_time.isoformat(timespec="seconds")
    bot_state["cooldown_until"] = (
        exit_time + datetime.timedelta(seconds=cooldown_seconds)
    ).isoformat(timespec="seconds") if cooldown_seconds > 0 else None

def get_trade_cooldown_remaining_seconds(now=None):
    cooldown_seconds = get_scalping_cooldown_seconds()
    if cooldown_seconds <= 0:
        return 0
    last_exit_at = bot_state.get("last_trade_exit_at")
    if not last_exit_at:
        return 0
    exit_time = pd.to_datetime(last_exit_at, errors="coerce")
    if pd.isna(exit_time):
        return 0
    exit_dt = exit_time.to_pydatetime()
    if exit_dt.tzinfo is not None:
        exit_dt = exit_dt.replace(tzinfo=None)
    now = now or datetime.datetime.now()
    elapsed = (now - exit_dt).total_seconds()
    return max(0, int(cooldown_seconds - elapsed))

# ─────────────────────────────────────────
# Indicator simulation (replace with real Dhan data)
# ─────────────────────────────────────────
price_history = [24150.0]
LIVE_PRICE_REFRESH_SECONDS = 5

def get_live_price_poll_interval_seconds():
    return max(1, int(safe_float(config.get("live_price_poll_interval_seconds"), LIVE_PRICE_REFRESH_SECONDS) or LIVE_PRICE_REFRESH_SECONDS))

def simulate_price_tick():
    last = price_history[-1]
    change = random.gauss(0, 35)
    new_price = round(max(22000, min(27000, last + change)), 2)
    price_history.append(new_price)
    if len(price_history) > 200:
        price_history.pop(0)
    return new_price

def compute_rsi(prices, period=14):
    if len(prices) < period + 1:
        return 50.0
    deltas = [prices[i] - prices[i-1] for i in range(1, len(prices))]
    gains  = [max(d, 0) for d in deltas[-period:]]
    losses = [abs(min(d, 0)) for d in deltas[-period:]]
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)

def compute_ema(prices, period):
    if len(prices) < period:
        return prices[-1]
    k = 2 / (period + 1)
    ema = sum(prices[:period]) / period
    for p in prices[period:]:
        ema = p * k + ema * (1 - k)
    return round(ema, 2)

def compute_pullback_signal(prices, ema_fast, ema_slow, cfg=None):
    cfg = cfg or config
    lookback = max(3, int(cfg.get("pullback_lookback_bars", 6) or 6))
    buffer_pct = max(0.0, float(cfg.get("pullback_ema_buffer_pct", 0.5) or 0.5))
    buffer = buffer_pct / 100
    recent = prices[-lookback:] if len(prices) >= lookback else prices[:]
    curr = prices[-1]
    prior = recent[:-1] if len(recent) > 1 else recent[:]
    recent_min = min(prior) if prior else curr
    recent_max = max(prior) if prior else curr

    bullish = (
        ema_fast > ema_slow and
        curr > ema_fast and
        recent_min <= ema_fast * (1 + buffer) and
        recent_min >= ema_slow * (1 - buffer)
    )
    bearish = (
        ema_fast < ema_slow and
        curr < ema_fast and
        recent_max >= ema_fast * (1 - buffer) and
        recent_max <= ema_slow * (1 + buffer)
    )
    signal = "bullish" if bullish else "bearish" if bearish else "neutral"
    return {
        "signal": signal,
        "lookback": lookback,
        "ema_buffer_pct": buffer_pct,
        "recent_min": round(recent_min, 2),
        "recent_max": round(recent_max, 2),
    }

def compute_scalping_signal(prices, cfg=None):
    cfg = cfg or config
    lookback = max(3, int(cfg.get("scalping_lookback_bars", 4) or 4))
    buffer_pct = max(0.0, float(cfg.get("scalping_ema_buffer_pct", 0.25) or 0.25))
    buffer = buffer_pct / 100
    recent = prices[-lookback:] if len(prices) >= lookback else prices[:]
    curr = prices[-1]
    prev = prices[-2] if len(prices) > 1 else curr
    prior = recent[:-1] if len(recent) > 1 else recent[:]
    recent_min = min(prior) if prior else curr
    recent_max = max(prior) if prior else curr

    fast_period = max(3, int(cfg.get("ma_fast", 9) or 9) - 4)
    slow_period = max(fast_period + 2, int(cfg.get("ma_slow", 21) or 21) - 8)
    scalp_fast = compute_ema(prices, fast_period)
    scalp_slow = compute_ema(prices, slow_period)

    bullish = (
        scalp_fast > scalp_slow and
        curr > scalp_fast and
        curr > prev and
        recent_min <= scalp_fast * (1 + buffer)
    )
    bearish = (
        scalp_fast < scalp_slow and
        curr < scalp_fast and
        curr < prev and
        recent_max >= scalp_fast * (1 - buffer)
    )
    signal = "bullish" if bullish else "bearish" if bearish else "neutral"
    return {
        "signal": signal,
        "lookback": lookback,
        "ema_buffer_pct": buffer_pct,
        "fast_period": fast_period,
        "slow_period": slow_period,
        "fast": scalp_fast,
        "slow": scalp_slow,
        "recent_min": round(recent_min, 2),
        "recent_max": round(recent_max, 2),
    }

def compute_signals(prices, cfg=None):
    cfg = cfg or config
    rsi_val  = compute_rsi(prices, cfg.get("rsi_period", 14))
    ema_fast = compute_ema(prices, cfg.get("ma_fast", 9))
    ema_slow = compute_ema(prices, cfg.get("ma_slow", 21))
    bo_bars  = cfg.get("breakout_bars", 20)
    recent   = prices[-bo_bars:] if len(prices) >= bo_bars else prices
    bo_high  = max(recent[:-1]) if len(recent) > 1 else recent[0]
    bo_low   = min(recent[:-1]) if len(recent) > 1 else recent[0]
    curr     = prices[-1]

    rsi_sig  = "bullish" if rsi_val < cfg.get("rsi_oversold", 30) else \
               "bearish" if rsi_val > cfg.get("rsi_overbought", 70) else "neutral"
    ma_sig   = "bullish" if ema_fast > ema_slow else \
               "bearish" if ema_fast < ema_slow else "neutral"
    bo_sig   = "bullish" if curr > bo_high else \
               "bearish" if curr < bo_low  else "neutral"
    pullback = compute_pullback_signal(prices, ema_fast, ema_slow, cfg)
    pull_sig = pullback["signal"]
    scalping = compute_scalping_signal(prices, cfg)
    scalp_sig = scalping["signal"]

    active = []
    if cfg.get("use_rsi",       True): active.append(rsi_sig)
    if cfg.get("use_ma",        True): active.append(ma_sig)
    if cfg.get("use_breakout",  True): active.append(bo_sig)

    logic  = cfg.get("signal_logic", "OR")
    bulls  = active.count("bullish")
    bears  = active.count("bearish")
    n      = len(active)
    if logic == "AND":
        combined = "bullish" if bulls == n else "bearish" if bears == n else "neutral"
    elif logic == "OR":
        combined = "bullish" if bulls >= 1 else "bearish" if bears >= 1 else "neutral"
    else:   # 2of3
        combined = "bullish" if bulls >= 2 else "bearish" if bears >= 2 else "neutral"

    strategy_mode = str(cfg.get("strategy_mode", "scalping") or "scalping").lower()
    if strategy_mode == "pullback":
        selected = pull_sig
        selected_source = "pullback"
    elif strategy_mode == "scalping":
        selected = scalp_sig
        selected_source = "scalping"
    else:
        selected = combined
        selected_source = "classic"

    return {
        "rsi":      {"value": rsi_val, "signal": rsi_sig},
        "ma":       {"fast": ema_fast, "slow": ema_slow, "signal": ma_sig},
        "breakout": {"high": round(bo_high,2), "low": round(bo_low,2), "signal": bo_sig},
        "pullback": pullback,
        "scalping": scalping,
        "combined": combined,
        "selected": selected,
        "selected_source": selected_source,
        "strategy_mode": strategy_mode,
    }

# ─────────────────────────────────────────
# Paper trading engine
# ─────────────────────────────────────────
def add_trade(trade_type, option_type, strike, entry_price, exit_price, qty, pnl, reason, extra=None):
    entry = {
        "id": len(trade_log) + 1,
        "timestamp": datetime.datetime.now().isoformat(),
        "type": trade_type,
        "option_type": option_type,
        "strike": strike,
        "entry_price": entry_price,
        "exit_price": exit_price,
        "qty": qty,
        "pnl": round(pnl, 2),
        "reason": reason,
        "mode": bot_state["mode"]
    }
    if isinstance(extra, dict):
        entry.update(extra)
    trade_log.insert(0, entry)
    save_trades()
    return entry

def get_atm_strike(price):
    if price is None or pd.isna(price):
        return None
    return int(round(float(price) / 50.0) * 50)

def resolve_atm_strike(atm_value, close_value):
    strike = safe_float(atm_value)
    if strike is not None:
        return int(round(strike))
    close = safe_float(close_value)
    return get_atm_strike(close) if close is not None else None

def get_selected_strike(base_strike, option_type, strike_type="ATM"):
    strike = int(round(safe_float(base_strike, 0) or 0))
    if strike <= 0:
        return strike

    step = 50
    normalized_type = str(strike_type or "ATM").strip().upper()
    offsets = {
        "ATM": 0,
        "1OTM": 1,
        "2OTM": 2,
        "1ITM": -1,
    }
    offset = offsets.get(normalized_type, 0)
    direction = 1 if str(option_type).upper() == "CE" else -1
    return strike + (offset * direction * step)

def get_stored_spot_history():
    path = DATA_ATM_5M_FILE if os.path.exists(DATA_ATM_5M_FILE) else ATM_SPOT_5M_FILE
    if not os.path.exists(path):
        return None
    frame = pd.read_csv(path)
    if frame.empty or "close" not in frame.columns:
        return None
    frame["timestamp"] = pd.to_datetime(frame.get("timestamp"), errors="coerce")
    frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
    frame = frame.dropna(subset=["timestamp", "close"]).sort_values("timestamp")
    return frame if not frame.empty else None

def get_live_option_spot_history():
    if not os.path.exists(LIVE_OPTION_CANDLES_5M_FILE):
        return None
    frame = pd.read_csv(LIVE_OPTION_CANDLES_5M_FILE)
    if frame.empty or "timestamp" not in frame.columns or "nifty_price" not in frame.columns:
        return None
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    frame["close"] = pd.to_numeric(frame["nifty_price"], errors="coerce")
    frame = frame.dropna(subset=["timestamp", "close"]).sort_values("timestamp")
    if frame.empty:
        return None
    return frame.groupby("timestamp", as_index=False)["close"].last()

def get_signal_spot_history():
    live_frame = get_live_option_spot_history()
    stored_frame = get_stored_spot_history()
    if live_frame is not None and not live_frame.empty:
        if stored_frame is None or stored_frame.empty:
            return live_frame
        live_ts = live_frame.iloc[-1]["timestamp"]
        stored_ts = stored_frame.iloc[-1]["timestamp"]
        if pd.notna(live_ts) and (pd.isna(stored_ts) or live_ts >= stored_ts):
            return live_frame
    return stored_frame

def extract_dhan_ltp(response, exchange_segment, security_id):
    if response.get("status") != "success":
        raise RuntimeError(parse_dhan_error(response))
    payload = response.get("data", {})
    data = payload.get("data", payload) if isinstance(payload, dict) else payload
    segment_data = data.get(exchange_segment, {}) if isinstance(data, dict) else {}
    value = segment_data.get(str(security_id))
    if value is None and str(security_id).isdigit():
        value = segment_data.get(int(security_id))
    if isinstance(value, dict):
        ltp = safe_float(value.get("last_price") or value.get("ltp"))
        if ltp is not None:
            return ltp
    raise RuntimeError(f"Could not read LTP for {exchange_segment}:{security_id}.")

def get_live_dhan_ltp(exchange_segment, security_id):
    global ltp_rate_limit_until
    dhan_client = get_dhan()
    if not dhan_client:
        raise RuntimeError("Dhan credentials are not configured.")
    cache_key = f"{exchange_segment}:{security_id}"
    cooldown_until = ltp_rate_limit_until.get(cache_key)
    if cooldown_until and time.time() < cooldown_until:
        raise RuntimeError(f"805 | Rate limit cooldown active for {cache_key}")
    response = dhan_client.ticker_data({exchange_segment: [int(security_id)]})
    if response.get("status") != "success":
        err = parse_dhan_error(response)
        if "805" in err or "Too many requests" in err:
            ltp_rate_limit_until[cache_key] = time.time() + 30
        raise RuntimeError(err)
    ltp_rate_limit_until.pop(cache_key, None)
    return extract_dhan_ltp(response, exchange_segment, security_id)

def get_live_dhan_ltp_batch(exchange_segment, security_ids):
    global ltp_rate_limit_until
    dhan_client = get_dhan()
    if not dhan_client:
        raise RuntimeError("Dhan credentials are not configured.")

    wanted_ids = []
    seen = set()
    for security_id in security_ids or []:
        sid = str(security_id).strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)
        wanted_ids.append(int(sid))

    if not wanted_ids:
        return {}

    cooldown_keys = [f"{exchange_segment}:{sid}" for sid in wanted_ids]
    for cache_key in cooldown_keys:
        cooldown_until = ltp_rate_limit_until.get(cache_key)
        if cooldown_until and time.time() < cooldown_until:
            raise RuntimeError(f"805 | Rate limit cooldown active for {cache_key}")

    response = dhan_client.ticker_data({exchange_segment: wanted_ids})
    if response.get("status") != "success":
        err = parse_dhan_error(response)
        if "805" in err or "Too many requests" in err:
            cooldown_until = time.time() + 30
            for cache_key in cooldown_keys:
                ltp_rate_limit_until[cache_key] = cooldown_until
        raise RuntimeError(err)

    for cache_key in cooldown_keys:
        ltp_rate_limit_until.pop(cache_key, None)

    prices = {}
    for sid in wanted_ids:
        try:
            prices[str(sid)] = round(extract_dhan_ltp(response, exchange_segment, sid), 2)
        except Exception:
            continue
    if not prices:
        raise RuntimeError(f"Could not read any LTPs for {exchange_segment}.")
    return prices

def get_dhan_position_rows():
    dhan_client = get_dhan()
    if not dhan_client:
        raise RuntimeError("Dhan credentials are not configured.")
    response = dhan_client.get_positions()
    if isinstance(response, dict) and response.get("status") != "success":
        raise RuntimeError(parse_dhan_error(response))
    data = response.get("data", response) if isinstance(response, dict) else response
    return data if isinstance(data, list) else []

def find_dhan_position_for_open_position(position):
    wanted_security_id = str(position.get("security_id") or "").strip()
    if not wanted_security_id:
        return None

    for row in get_dhan_position_rows():
        if not isinstance(row, dict):
            continue
        row_security_id = str(
            row.get("securityId") or
            row.get("security_id") or
            row.get("instrumentId") or
            row.get("instrument_id") or
            ""
        ).strip()
        if row_security_id == wanted_security_id:
            net_qty = first_safe_float(row, "netQty", "netQuantity", "quantity", default=0.0) or 0.0
            if net_qty != 0:
                return row
    return None

def apply_broker_position_snapshot(position, broker_position, refreshed_at):
    ltp = first_safe_float(
        broker_position,
        "lastTradedPrice", "lastPrice", "ltp", "LTP", "markToMarketPrice",
    )
    broker_pnl = first_safe_float(
        broker_position,
        "unrealizedProfit", "unrealisedProfit", "unrealizedPnl",
        "unrealisedPnl", "unrealizedPNL", "unrealisedPNL", "mtm", "pnl",
    )
    net_qty = first_safe_float(broker_position, "netQty", "netQuantity", "quantity")

    if ltp is not None and ltp > 0:
        position["current_price"] = round(ltp, 2)
    if broker_pnl is None:
        current_price = safe_float(position.get("current_price"), position["entry_price"]) or position["entry_price"]
        broker_pnl = (current_price - position["entry_price"]) * position["qty"]

    position["unrealized"] = round(broker_pnl, 2)
    position["pnl_source"] = "Dhan positions"
    position["broker_position"] = broker_position
    position["broker_position_updated_at"] = refreshed_at.isoformat()
    if net_qty is not None:
        position["broker_net_qty"] = int(net_qty) if float(net_qty).is_integer() else net_qty
    return True

def get_live_nifty_price():
    dhan_client = get_dhan()
    if not dhan_client:
        raise RuntimeError("Dhan credentials are not configured.")
    response = dhan_client.ohlc_data({"IDX_I": [13]})
    if response.get("status") != "success":
        raise RuntimeError(response.get("remarks") or response.get("data") or "Dhan NIFTY OHLC request failed.")
    payload = response.get("data", {})
    data = payload.get("data", payload) if isinstance(payload, dict) else payload
    nifty_data = data.get("IDX_I", {}).get("13", {}) if isinstance(data, dict) else {}
    price = safe_float(nifty_data.get("last_price"))
    if price is None:
        price = safe_float(nifty_data.get("ohlc", {}).get("close"))
    if price is None:
        raise RuntimeError("Could not read live NIFTY price from Dhan.")
    return round(price, 2)

def build_live_option_contracts(atm_strike, trade_date, open_position=None):
    contracts = {}

    def add_contract(label, strike, option_type):
        contract = lookup_nifty_option_contract(trade_date, strike, option_type)
        if contract is None:
            logger.warning("Could not map live %s %s contract for %s", label, option_type, strike)
            return
        sid = str(contract["SEM_SMST_SECURITY_ID"])
        contracts[sid] = {
            "label": label,
            "prefix": f"{label.lower()}_{option_type.lower()}",
            "symbol": contract.get("SEM_TRADING_SYMBOL"),
            "security_id": sid,
            "strike": int(round(safe_float(contract.get("SEM_STRIKE_PRICE"), strike) or strike)),
            "option_type": option_type,
            "expiry": pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat(),
        }

    for option_type in ("CE", "PE"):
        otm_direction = 1 if option_type == "CE" else -1
        itm_direction = -otm_direction
        add_contract("ATM", atm_strike, option_type)
        add_contract("1_ITM", atm_strike + (itm_direction * 50), option_type)
        add_contract("2_ITM", atm_strike + (itm_direction * 100), option_type)
        add_contract("1_OTM", atm_strike + (otm_direction * 50), option_type)

    open_position = open_position or {}
    open_sid = str(open_position.get("security_id") or "").strip()
    if open_sid and open_sid not in contracts:
        contracts[open_sid] = {
            "label": "OPEN_POSITION",
            "prefix": "open_position",
            "symbol": open_position.get("option_type"),
            "security_id": open_sid,
            "strike": int(round(safe_float(open_position.get("strike"), atm_strike) or atm_strike)),
            "option_type": str(open_position.get("option_type") or "").upper(),
            "expiry": open_position.get("expiry"),
        }
    return contracts

def build_live_option_tick_rows(snapshot):
    if not isinstance(snapshot, dict):
        return []
    timestamp = pd.to_datetime(snapshot.get("timestamp"), errors="coerce")
    if pd.isna(timestamp):
        timestamp = pd.Timestamp.now()
    rows = []
    for sid, info in (snapshot.get("legs") or {}).items():
        price = safe_float(info.get("price"))
        rows.append({
            "timestamp": timestamp.isoformat(),
            "date": timestamp.date().isoformat(),
            "time": timestamp.strftime("%H:%M:%S"),
            "label": info.get("label") or info.get("prefix"),
            "option_type": info.get("option_type"),
            "strike": info.get("strike"),
            "security_id": str(sid),
            "trading_symbol": info.get("symbol"),
            "expiry": info.get("expiry"),
            "current_price": price,
            "nifty_price": snapshot.get("nifty_price"),
            "atm_strike": snapshot.get("atm_strike"),
        })
    return rows

def build_open_position_pnl_row(snapshot, refreshed_at):
    pos = bot_state.get("open_position")
    if not pos:
        return None
    security_id = str(pos.get("security_id") or "").strip()
    current_price = safe_float(pos.get("current_price"))
    if snapshot and security_id:
        current_price = safe_float((snapshot.get("prices") or {}).get(security_id), current_price)
    if current_price is None:
        current_price = safe_float(pos.get("entry_price"))
    entry_price = safe_float(pos.get("entry_price"))
    qty = int(safe_float(pos.get("qty"), 0) or 0)
    if entry_price is None or current_price is None or qty <= 0:
        logger.warning("Skipping live P&L storage because open position data is incomplete: %s", pos)
        return None
    pnl = round((current_price - entry_price) * qty, 2)
    return {
        "timestamp": refreshed_at.isoformat(),
        "date": refreshed_at.date().isoformat(),
        "time": refreshed_at.strftime("%H:%M:%S"),
        "mode": bot_state.get("mode"),
        "option_type": pos.get("option_type"),
        "strike": pos.get("strike"),
        "security_id": security_id,
        "expiry": pos.get("expiry"),
        "entry_price": entry_price,
        "current_price": round(current_price, 2),
        "qty": qty,
        "pnl": pnl,
        "pnl_source": pos.get("pnl_source"),
        "entry_time": pos.get("entry_time"),
        "nifty_price": snapshot.get("nifty_price") if isinstance(snapshot, dict) else bot_state.get("nifty_price"),
    }

def persist_live_market_snapshot(snapshot):
    tick_rows = build_live_option_tick_rows(snapshot)
    if tick_rows:
        tick_fields = [
            "timestamp", "date", "time", "label", "option_type", "strike", "security_id",
            "trading_symbol", "expiry", "current_price", "nifty_price", "atm_strike",
        ]
        with live_data_lock:
            append_csv_rows(LIVE_OPTION_TICKS_FILE, tick_rows, tick_fields)
        update_live_option_candle_file(LIVE_OPTION_CANDLES_3M_FILE, tick_rows, 3)
        update_live_option_candle_file(LIVE_OPTION_CANDLES_5M_FILE, tick_rows, 5)

    refreshed_at = pd.to_datetime(snapshot.get("timestamp"), errors="coerce") if isinstance(snapshot, dict) else pd.Timestamp.now()
    if pd.isna(refreshed_at):
        refreshed_at = pd.Timestamp.now()
    pnl_row = build_open_position_pnl_row(snapshot, refreshed_at.to_pydatetime())
    if pnl_row:
        pnl_fields = [
            "timestamp", "date", "time", "mode", "option_type", "strike", "security_id",
            "expiry", "entry_price", "current_price", "qty", "pnl", "pnl_source",
            "entry_time", "nifty_price",
        ]
        with live_data_lock:
            append_csv_rows(LIVE_PNL_TICKS_FILE, [pnl_row], pnl_fields)

def update_open_position_from_snapshot(snapshot, refreshed_at=None):
    pos = bot_state.get("open_position")
    if not pos or not isinstance(snapshot, dict):
        return False
    wanted_security_id = str(pos.get("security_id") or "").strip()
    if not wanted_security_id:
        return False
    current_price = safe_float((snapshot.get("prices") or {}).get(wanted_security_id))
    if current_price is None or current_price <= 0:
        return False
    current_price = round(current_price, 2)
    pos["current_price"] = current_price
    pos["unrealized"] = round((current_price - pos["entry_price"]) * pos["qty"], 2)
    pos["pnl_source"] = "Dhan option chain"
    pos["broker_position_updated_at"] = (refreshed_at or datetime.datetime.now()).isoformat(timespec="seconds")
    bot_state["last_update"] = pos["broker_position_updated_at"]
    if bot_state.get("running"):
        close_paper_position_if_exit_hit(current_price)
    return True

def is_live_market_snapshot_fresh(max_age_seconds=LIVE_MARKET_STALE_SECONDS):
    timestamp = bot_state.get("market_snapshot_updated_at") or latest_live_market_snapshot_at
    if not timestamp:
        return False
    try:
        age = (datetime.datetime.now() - datetime.datetime.fromisoformat(str(timestamp))).total_seconds()
        return age <= max_age_seconds
    except Exception:
        return False

def flag_market_data_stale(reason):
    reason = str(reason or "Live market data is stale.").strip()
    current = str(bot_state.get("market_data_warning") or "")
    current_is_dhan_failure = "Dhan" in current and (
        "Data API" in current or
        "Dhan request failed" in current or
        "live option refresh failed" in current
    )
    new_is_fallback_gap = "No stored option candle" in reason
    if current_is_dhan_failure and new_is_fallback_gap:
        return
    bot_state["market_data_warning"] = reason
    logger.warning(reason)

def clear_market_data_stale_flag():
    reason = str(bot_state.get("market_data_warning") or "")
    stale_markers = (
        "Dhan live option refresh failed",
        "Live market data is stale",
        "Live 5-second market snapshot unavailable",
        "Live 5-second option refresh unavailable",
    )
    if any(marker in reason for marker in stale_markers):
        bot_state["market_data_warning"] = None

def get_live_market_snapshot(force=False):
    global latest_live_market_snapshot, latest_live_market_snapshot_at
    now = datetime.datetime.now()
    today = now.date()
    expiry = get_configured_nifty_expiry(today)
    if expiry is None:
        raise RuntimeError("No configured NIFTY expiry found for Dhan option chain.")
    expiry_str = expiry.isoformat()
    if not force and latest_live_market_snapshot_at and latest_live_market_snapshot:
        try:
            elapsed = (now - datetime.datetime.fromisoformat(latest_live_market_snapshot_at)).total_seconds()
            cached_expiry = str(latest_live_market_snapshot.get("expiry") or "")
            if elapsed < get_live_price_poll_interval_seconds() and cached_expiry == expiry_str:
                return latest_live_market_snapshot
        except Exception:
            pass

    try:
        response = get_dhan().option_chain(
            under_security_id=13,
            under_exchange_segment="IDX_I",
            expiry=expiry_str,
        )
        snapshot = build_live_market_snapshot_from_option_chain(
            response,
            expiry,
            now,
            bot_state.get("open_position"),
        )
        latest_live_market_snapshot = snapshot
        latest_live_market_snapshot_at = snapshot["timestamp"]
        bot_state["market_snapshot"] = snapshot
        bot_state["market_snapshot_updated_at"] = snapshot["timestamp"]
        bot_state["nifty_price"] = snapshot["nifty_price"]
        update_open_position_from_snapshot(snapshot, now)
        persist_live_market_snapshot(snapshot)
        clear_market_data_stale_flag()
        return snapshot
    except Exception as e:
        logger.warning("Live market snapshot unavailable, reusing latest snapshot if present: %s", e)
        if (
            latest_live_market_snapshot and
            str(latest_live_market_snapshot.get("expiry") or "") == expiry_str and
            is_live_market_snapshot_fresh(max(get_live_price_poll_interval_seconds() * 2, LIVE_MARKET_STALE_SECONDS))
        ):
            return latest_live_market_snapshot
        flag_market_data_stale(f"Dhan live option refresh failed: {e}")
        raise

def get_live_option_contract_and_price(trade_date, strike, option_type):
    contract = lookup_nifty_option_contract(trade_date, strike, option_type)
    if contract is None:
        raise RuntimeError(f"Could not map live {option_type} contract for strike {strike}.")
    security_id = str(contract["SEM_SMST_SECURITY_ID"])

    try:
        snapshot = get_live_market_snapshot(force=False)
        live_price = safe_float((snapshot.get("prices") or {}).get(security_id)) if isinstance(snapshot, dict) else None
        if live_price is not None and live_price > 0:
            return contract, round(live_price, 2)
        snapshot_contract, premium = get_contract_from_live_snapshot(strike, option_type, snapshot)
        snapshot_expiry = (
            pd.to_datetime(snapshot_contract.get("SEM_EXPIRY_DATE"), errors="coerce").date()
            if snapshot_contract is not None else None
        )
        contract_expiry = pd.to_datetime(contract.get("SEM_EXPIRY_DATE"), errors="coerce").date()
        if snapshot_contract is not None and snapshot_expiry == contract_expiry and premium is not None:
            return contract, premium
    except Exception as e:
        logger.warning("Live option-chain contract lookup failed for %s %s: %s", strike, option_type, e)

    try:
        premium = round(get_live_dhan_ltp("NSE_FNO", security_id), 2)
    except Exception as e:
        archived = load_option_archive(contract)
        if archived.empty:
            raise
        premium = round(float(archived.iloc[-1]["close"]), 2)
        logger.warning("Using latest stored %s %s premium because live Dhan LTP failed: %s", strike, option_type, e)
    return contract, premium

def get_archived_option_row(contract, trade_date=None, as_of_timestamp=None):
    archived = load_option_archive(contract)
    if archived.empty:
        return None

    frame = archived
    if trade_date is not None:
        frame = frame.loc[frame["timestamp"].dt.date == trade_date]
    if as_of_timestamp is not None:
        candle_ts = pd.to_datetime(as_of_timestamp, errors="coerce")
        if pd.notna(candle_ts):
            frame = frame.loc[frame["timestamp"] <= candle_ts]

    if frame.empty:
        return None
    return frame.iloc[-1]

def get_paper_option_contract_and_price(trade_date, strike, option_type, as_of_timestamp=None):
    contract = lookup_nifty_option_contract(trade_date, strike, option_type)
    if contract is None:
        raise RuntimeError(f"Could not map paper {option_type} contract for strike {strike}.")

    opt_row = get_archived_option_row(contract, trade_date=trade_date, as_of_timestamp=as_of_timestamp)
    if opt_row is None:
        raise RuntimeError(
            f"No stored option candle found for paper {option_type} {strike} "
            f"on {trade_date.isoformat()} up to {as_of_timestamp}."
        )

    premium = round(float(opt_row["close"]), 2)
    return contract, premium

def get_fast_position_snapshot_price(position):
    """Return the same latest option price shown by the ATM/ITM dashboard tiles."""
    frame = get_stored_spot_history()
    if frame is None or frame.empty:
        return None, None, None

    latest_rows = build_enriched_atm_rows(frame.tail(1).copy())
    if not latest_rows:
        return None, None, None

    latest = latest_rows[-1]
    option_type = str(position.get("option_type") or "").upper()
    wanted_security_id = str(position.get("security_id") or "").strip()
    wanted_strike = safe_float(position.get("strike"))
    if option_type not in ("CE", "PE"):
        return None, latest, None

    prefixes = ("ce", "itm_ce", "otm_ce") if option_type == "CE" else ("pe", "itm_pe", "otm_pe")
    for prefix in prefixes:
        price = safe_float(latest.get(f"{prefix}_close"))
        if price is None or price <= 0:
            continue

        snapshot_security_id = str(latest.get(f"{prefix}_security_id") or "").strip()
        snapshot_strike = safe_float(latest.get(f"{prefix}_strike"))
        security_matches = wanted_security_id and snapshot_security_id == wanted_security_id
        strike_matches = wanted_strike is not None and snapshot_strike is not None and int(round(wanted_strike)) == int(round(snapshot_strike))
        if security_matches or strike_matches:
            return round(price, 2), latest, prefix

    return None, latest, None

def get_position_market_price(position, mode="paper", valuation_timestamp=None, live_snapshot=None):
    candle_ts = pd.to_datetime(valuation_timestamp, errors="coerce")
    trade_date = candle_ts.date() if pd.notna(candle_ts) else datetime.date.today()
    strike = position["strike"]
    option_type = position["option_type"]

    contract = None
    if live_snapshot:
        wanted_security_id = str(position.get("security_id") or "").strip()
        live_prices = live_snapshot.get("prices", {}) if isinstance(live_snapshot, dict) else {}
        live_price = safe_float(live_prices.get(wanted_security_id))
        if live_price is not None and live_price > 0:
            return contract, round(live_price, 2)

    should_try_live = bool(position.get("security_id")) and (
        mode == "live" or trade_date == datetime.date.today()
    )
    if should_try_live:
        try:
            premium = round(get_live_dhan_ltp("NSE_FNO", position["security_id"]), 2)
            return contract, premium
        except Exception as e:
            logger.warning("Live Dhan LTP failed for open %s %s %s: %s", strike, option_type, position.get("security_id"), e)

    fast_price, _, prefix = get_fast_position_snapshot_price(position)
    if fast_price is not None:
        logger.info("Using fast %s option snapshot for open %s %s: %.2f", prefix, strike, option_type, fast_price)
        return contract, fast_price

    contract = lookup_nifty_option_contract(trade_date, strike, option_type)
    if contract is None:
        raise RuntimeError(f"Could not map contract for open {option_type} {strike}.")

    opt_row = get_archived_option_row(contract, trade_date=trade_date, as_of_timestamp=valuation_timestamp)
    if opt_row is None:
        raise RuntimeError(
            f"No stored option candle found for open {option_type} {strike} "
            f"on {trade_date.isoformat()} up to {valuation_timestamp}."
        )

    premium = round(float(opt_row["close"]), 2)
    return contract, premium

def calculate_position_size(capital, premium, lot_size, brokerage=20):
    available_capital = safe_float(capital, 0.0) or 0.0
    option_premium = safe_float(premium)
    per_lot_size = int(safe_float(lot_size, 0) or 0)
    brokerage_cost = max(0.0, safe_float(brokerage, 20.0) or 20.0) * 2

    if available_capital <= 0 or option_premium is None or option_premium <= 0 or per_lot_size <= 0:
        return 0, 0, 0.0

    per_lot_cost = option_premium * per_lot_size + brokerage_cost
    if per_lot_cost <= 0:
        return 0, 0, 0.0

    affordable_lots = int(available_capital // per_lot_cost)
    qty = affordable_lots * per_lot_size
    return affordable_lots, qty, round(per_lot_cost, 2)

def find_numeric_value(data, keys):
    wanted = {str(key).lower() for key in keys}
    if isinstance(data, dict):
        for key, value in data.items():
            if str(key).lower() in wanted:
                number = safe_float(value)
                if number is not None:
                    return number
        for value in data.values():
            found = find_numeric_value(value, keys)
            if found is not None:
                return found
    elif isinstance(data, list):
        for item in data:
            found = find_numeric_value(item, keys)
            if found is not None:
                return found
    return None

def extract_available_margin(fund_limits_response):
    keys = (
        "availabelBalance",
        "availableBalance",
        "available_balance",
        "availableMargin",
        "available_margin",
        "netAvailableBalance",
        "net_available_balance",
    )
    return find_numeric_value(fund_limits_response, keys)

def extract_account_balance(fund_limits_response):
    keys = (
        "availabelBalance",
        "availableBalance",
        "available_balance",
        "availableMargin",
        "available_margin",
        "netAvailableBalance",
        "net_available_balance",
        "balance",
        "accountBalance",
        "account_balance",
        "ledgerBalance",
        "ledger_balance",
        "clearBalance",
        "clear_balance",
    )
    return find_numeric_value(fund_limits_response, keys)

def get_position_sizing_capital(mode, fallback_capital):
    fallback = safe_float(fallback_capital, 0.0) or 0.0
    if mode != "live":
        return fallback, "bot portfolio"
    try:
        dhan_client = get_dhan()
        if not dhan_client:
            return fallback, "bot portfolio"
        limits = dhan_client.get_fund_limits()
        margin = extract_available_margin(limits)
        if margin and margin > 0:
            return round(margin, 2), "Dhan available margin"
        logger.warning("Could not read available margin from Dhan fund limits: %s", limits)
    except Exception as e:
        logger.warning("Dhan fund limit unavailable; using bot portfolio for sizing: %s", e)
    return fallback, "bot portfolio"

def calculate_daily_loss_limit_amount(reference_capital, loss_pct):
    capital = max(0.0, safe_float(reference_capital, 0.0) or 0.0)
    pct = min(MAX_DAILY_LOSS_PCT, max(0.0, safe_float(loss_pct, 0.0) or 0.0))
    return round(capital * pct / 100.0, 2)

def get_dhan_response_data(response):
    if not isinstance(response, dict):
        return {}
    data = response.get("data")
    if isinstance(data, list):
        return data[0] if data and isinstance(data[0], dict) else {}
    return data if isinstance(data, dict) else {}

def get_dhan_order_id(response):
    data = get_dhan_response_data(response)
    for key in ("orderId", "order_id", "id"):
        value = data.get(key) or response.get(key)
        if value:
            return str(value)
    return None

def assert_dhan_success(response, action):
    if not isinstance(response, dict):
        raise RuntimeError(f"{action} failed: empty Dhan response")
    if str(response.get("status", "")).lower() == "success":
        return
    raise RuntimeError(f"{action} failed: {parse_dhan_error(response)}")

def get_live_product_type():
    product = str(config.get("live_order_product_type", "INTRADAY")).strip().upper()
    return product or "INTRADAY"

def place_live_market_order(security_id, transaction_type, quantity, tag):
    dhan_client = get_dhan()
    if not dhan_client:
        raise RuntimeError("Dhan credentials are not configured.")
    if not security_id:
        raise RuntimeError("Cannot place live order without security_id.")
    qty = int(quantity or 0)
    if qty <= 0:
        raise RuntimeError("Cannot place live order with zero quantity.")

    response = dhan_client.place_order(
        security_id=str(security_id),
        exchange_segment="NSE_FNO",
        transaction_type=str(transaction_type).upper(),
        quantity=qty,
        order_type="MARKET",
        product_type=get_live_product_type(),
        price=0,
        trigger_price=0,
        validity="DAY",
        tag=tag,
    )
    assert_dhan_success(response, f"Dhan {transaction_type} order")
    return response, get_dhan_order_id(response)

def calculate_super_order_prices(entry_price, risk_profile=None):
    entry = round(float(entry_price), 2)
    profile = risk_profile or get_risk_profile(config)
    sl_pct = safe_float(profile.get("sl_pct", 10), 10.0) or 10.0
    tp_pct = safe_float(profile.get("tp_pct", 50), 50.0) or 50.0
    trailing_pct = safe_float(profile.get("trailing_sl_pct", 0), 0.0) or 0.0
    activation_pct = safe_float(profile.get("trailing_activation_pct"), 0.0) or 0.0

    target_price = round(entry * (1 + tp_pct / 100), 2)
    stop_loss_price = round(entry * (1 - sl_pct / 100), 2)
    broker_trailing_enabled = not (
        str(profile.get("strategy_mode") or "").strip().lower() == "scalping"
        and activation_pct > 0
    )
    trailing_jump = round(entry * trailing_pct / 100, 2) if trailing_pct > 0 and broker_trailing_enabled else 0.0
    return target_price, stop_loss_price, trailing_jump

def place_live_super_order(security_id, quantity, entry_price, tag, risk_profile=None):
    dhan_client = get_dhan()
    if not dhan_client:
        raise RuntimeError("Dhan credentials are not configured.")
    if not security_id:
        raise RuntimeError("Cannot place live super order without security_id.")
    qty = int(quantity or 0)
    if qty <= 0:
        raise RuntimeError("Cannot place live super order with zero quantity.")

    target_price, stop_loss_price, trailing_jump = calculate_super_order_prices(entry_price, risk_profile)
    response = dhan_client.place_super_order(
        security_id=str(security_id),
        exchange_segment="NSE_FNO",
        transaction_type="BUY",
        quantity=qty,
        order_type="MARKET",
        product_type="INTRADAY",
        price=round(float(entry_price), 2),
        targetPrice=target_price,
        stopLossPrice=stop_loss_price,
        trailingJump=trailing_jump,
        tag=tag,
    )
    assert_dhan_success(response, "Dhan super order")
    return response, get_dhan_order_id(response), {
        "target_price": target_price,
        "stop_loss_price": stop_loss_price,
        "trailing_jump": trailing_jump,
    }

def get_live_super_order_snapshot(order_id):
    if not order_id:
        return {}
    response = get_dhan().get_super_order_list()
    assert_dhan_success(response, "Dhan super order list")
    data = response.get("data") if isinstance(response, dict) else None
    orders = data if isinstance(data, list) else response if isinstance(response, list) else []
    for order in orders:
        if isinstance(order, dict) and str(order.get("orderId")) == str(order_id):
            return order
    return {}

def get_triggered_super_order_leg(order):
    for leg in order.get("legDetails", []) if isinstance(order, dict) else []:
        status = str(leg.get("orderStatus", "")).upper()
        triggered_qty = int(safe_float(leg.get("triggeredQuantity"), 0) or 0)
        if status in ("TRIGGERED", "TRADED", "CLOSED") or triggered_qty > 0:
            return leg
    return None

def cancel_live_super_exit_legs(order_id):
    if not order_id:
        return []
    responses = []
    dhan_client = get_dhan()
    for leg_name in ("TARGET_LEG", "STOP_LOSS_LEG"):
        try:
            responses.append(dhan_client.cancel_super_order(order_id, leg_name))
        except Exception as e:
            logger.warning("Could not cancel %s for super order %s: %s", leg_name, order_id, e)
    return responses

def get_live_order_snapshot(order_id):
    if not order_id:
        return {}
    response = get_dhan().get_order_by_id(order_id)
    assert_dhan_success(response, "Dhan order status")
    return get_dhan_response_data(response)

def get_live_order_fill_price(order_id, fallback_price):
    try:
        order = get_live_order_snapshot(order_id)
    except Exception as e:
        logger.warning("Could not confirm live order fill for %s: %s", order_id, e)
        return fallback_price, "UNKNOWN", {}
    status = str(order.get("orderStatus") or order.get("status") or "").upper()
    if status in ("REJECTED", "CANCELLED", "CANCELED"):
        reason = order.get("omsErrorDescription") or order.get("remarks") or status
        raise RuntimeError(f"Live order {order_id} was {status}: {reason}")
    for key in ("averageTradedPrice", "avgTradedPrice", "tradedPrice", "price"):
        traded = safe_float(order.get(key))
        if traded and traded > 0:
            return round(traded, 2), status, order
    return fallback_price, status, order

def reset_bot_state(clear_trades=False):
    global trade_log
    bot_state.update({
        "running": False,
        "status": "idle",
        "today_pnl": 0.0,
        "total_pnl": 0.0,
        "trades_today": 0,
        "total_trades": 0,
        "wins": 0,
        "open_position": None,
        "blocked_reason": None,
        "market_data_warning": None,
        "portfolio": config.get("initial_capital", 10000),
        "last_update": None,
        "last_live_price_update": None,
        "market_snapshot": None,
        "market_snapshot_updated_at": None,
        "last_daily_reset_date": None,
        "last_trade_exit_at": None,
        "cooldown_until": None,
    })
    if clear_trades:
        trade_log = []
        save_trades()

def get_open_position_risk_profile(position):
    strategy_mode = str(
        position.get("strategy_mode") or config.get("strategy_mode", "scalping") or "scalping"
    ).strip().lower()
    defaults = get_risk_profile(config, strategy_mode)
    return {
        "strategy_mode": strategy_mode,
        "sl_pct": normalize_percent_setting(position.get("sl_pct"), defaults["sl_pct"]),
        "tp_pct": normalize_percent_setting(position.get("tp_pct"), defaults["tp_pct"]),
        "trailing_sl_pct": normalize_percent_setting(position.get("trailing_sl_pct"), defaults["trailing_sl_pct"]),
        "trailing_activation_pct": normalize_percent_setting(position.get("trailing_activation_pct"), defaults["trailing_activation_pct"]),
    }

def is_trailing_stop_active(entry_price, peak_price, risk_profile):
    trailing_pct = safe_float(risk_profile.get("trailing_sl_pct"), 0.0) or 0.0
    if trailing_pct <= 0:
        return False
    if str(risk_profile.get("strategy_mode") or "").strip().lower() != "scalping":
        return peak_price > entry_price
    activation_pct = normalize_percent_setting(risk_profile.get("trailing_activation_pct"), 0.0, 0.0, 500.0)
    if activation_pct <= 0:
        return peak_price > entry_price
    if entry_price <= 0:
        return False
    peak_profit_pct = (peak_price - entry_price) / entry_price * 100.0
    return peak_profit_pct >= activation_pct

def refresh_open_position_risk_prices(position, risk_profile, current_price):
    entry_price = safe_float(position.get("entry_price"), 0.0) or 0.0
    peak_price = max(
        safe_float(position.get("peak_price")) or entry_price,
        safe_float(current_price, entry_price) or entry_price,
    )
    position["peak_price"] = round(peak_price, 2)
    position["sl_value"] = round(entry_price * (1 - risk_profile["sl_pct"] / 100.0), 2)
    position["tp_value"] = round(entry_price * (1 + risk_profile["tp_pct"] / 100.0), 2)
    position["trailing_activation_pct"] = risk_profile.get("trailing_activation_pct", position.get("trailing_activation_pct"))
    if is_trailing_stop_active(entry_price, peak_price, risk_profile):
        position["trailing_stop_price"] = round(peak_price * (1 - risk_profile["trailing_sl_pct"] / 100.0), 2)
    else:
        position.pop("trailing_stop_price", None)
    return peak_price

def close_paper_open_position(current_price, exit_reason, risk_profile):
    pos = bot_state.get("open_position")
    if not pos:
        return False
    exit_price = round(safe_float(current_price, pos["entry_price"]) or pos["entry_price"], 2)
    pnl = round((exit_price - pos["entry_price"]) * pos["qty"] - 40, 2)
    bot_state["today_pnl"] = round(bot_state["today_pnl"] + pnl, 2)
    bot_state["total_pnl"] = round(bot_state["total_pnl"] + pnl, 2)
    bot_state["portfolio"] = round(bot_state["portfolio"] + pnl, 2)
    bot_state["total_trades"] += 1
    bot_state["trades_today"] += 1
    if pnl > 0:
        bot_state["wins"] += 1
    add_trade("EXIT", pos["option_type"], pos["strike"],
              pos["entry_price"], exit_price, pos["qty"], pnl, exit_reason, {
              "security_id": pos.get("security_id"),
              "entry_order_id": pos.get("entry_order_id"),
              "super_order_id": pos.get("super_order_id"),
              "strategy_mode": risk_profile["strategy_mode"],
              "sl_pct": risk_profile["sl_pct"],
              "tp_pct": risk_profile["tp_pct"],
              "trailing_sl_pct": risk_profile["trailing_sl_pct"],
              "trailing_activation_pct": risk_profile["trailing_activation_pct"],
          })
    bot_state["open_position"] = None
    mark_trade_exit_cooldown()
    bot_state["last_update"] = datetime.datetime.now().isoformat()
    logger.info("[BOT] PAPER EXIT %s %s pnl=₹%s reason=%s",
                pos["option_type"], pos["strike"], pnl, exit_reason)
    return True

def close_paper_position_if_exit_hit(current_price):
    pos = bot_state.get("open_position")
    if not pos or bot_state.get("mode") != "paper":
        return False
    entry_price = safe_float(pos.get("entry_price"))
    curr_premium = safe_float(current_price)
    if entry_price is None or entry_price <= 0 or curr_premium is None:
        return False

    risk_profile = get_open_position_risk_profile(pos)
    peak_price = refresh_open_position_risk_prices(pos, risk_profile, curr_premium)
    pct_chg = (curr_premium - entry_price) / entry_price * 100

    exit_reason = None
    if pct_chg <= -risk_profile["sl_pct"]:
        exit_reason = f"Stop loss hit ({risk_profile['sl_pct']}%)"
    elif pct_chg >= risk_profile["tp_pct"]:
        exit_reason = f"Target hit ({risk_profile['tp_pct']}%)"
    elif is_trailing_stop_active(entry_price, peak_price, risk_profile):
        trailing_stop_price = peak_price * (1 - risk_profile["trailing_sl_pct"] / 100)
        if curr_premium <= trailing_stop_price:
            exit_reason = f"Trailing stop hit ({risk_profile['trailing_sl_pct']}%)"

    if not exit_reason:
        apply_risk_profile(pos, risk_profile)
        return False
    return close_paper_open_position(curr_premium, exit_reason, risk_profile)

def refresh_live_open_position_prices(force=False):
    now = datetime.datetime.now()
    last_refresh = bot_state.get("last_live_price_update")
    if not force and last_refresh:
        try:
            elapsed = (now - datetime.datetime.fromisoformat(last_refresh)).total_seconds()
            if elapsed < get_live_price_poll_interval_seconds():
                return
        except Exception:
            pass

    changed = False
    refresh_ok = False
    snapshot = None
    try:
        snapshot = get_live_market_snapshot(force=force)
        if snapshot:
            refresh_ok = True
            bot_state["market_snapshot"] = snapshot
            bot_state["market_snapshot_updated_at"] = snapshot.get("timestamp")
            live_nifty = safe_float(snapshot.get("nifty_price"))
            if live_nifty is not None and safe_float(bot_state.get("nifty_price")) != live_nifty:
                bot_state["nifty_price"] = live_nifty
                changed = True
    except Exception as e:
        flag_market_data_stale(f"Live 5-second market snapshot unavailable: {e}")
        logger.warning("Live 5-second market snapshot unavailable: %s", e)

    if not bot_state.get("running") and not bot_state.get("open_position"):
        if refresh_ok:
            bot_state["last_live_price_update"] = now.isoformat()
        if changed:
            bot_state["last_update"] = now.isoformat()
        return

    pos = bot_state.get("open_position")
    if pos:
        try:
            snapshot_price = None
            wanted_security_id = str(pos.get("security_id") or "").strip()
            if snapshot and wanted_security_id:
                snapshot_price = safe_float((snapshot.get("prices") or {}).get(wanted_security_id))

            if snapshot_price is not None and snapshot_price > 0:
                curr_premium = round(snapshot_price, 2)
                pos["current_price"] = curr_premium
                pos["unrealized"] = round((curr_premium - pos["entry_price"]) * pos["qty"], 2)
                pos["pnl_source"] = "Live market snapshot"
                pos["broker_position_updated_at"] = now.isoformat()
            else:
                broker_position = find_dhan_position_for_open_position(pos)
                if broker_position:
                    apply_broker_position_snapshot(pos, broker_position, now)
                else:
                    contract, curr_premium = get_position_market_price(
                        pos,
                        mode=bot_state.get("mode", "paper"),
                        live_snapshot=snapshot,
                    )
                    pos["pnl_source"] = "Live market snapshot" if snapshot else "Live LTP"
                    if contract is not None:
                        pos["security_id"] = str(contract["SEM_SMST_SECURITY_ID"])
                        pos["expiry"] = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat()
                    unrealized = round((curr_premium - pos["entry_price"]) * pos["qty"], 2)
                    pos["current_price"] = curr_premium
                    pos["unrealized"] = unrealized
                    pos["broker_position_updated_at"] = now.isoformat()
            risk_profile = get_open_position_risk_profile(pos)
            refresh_open_position_risk_prices(pos, risk_profile, pos.get("current_price"))
            if bot_state.get("running"):
                close_paper_position_if_exit_hit(pos.get("current_price"))
            changed = True
            refresh_ok = True
            clear_market_data_stale_flag()
        except Exception as e:
            flag_market_data_stale(f"Live 5-second option refresh unavailable: {e}")
            logger.warning("Live 5-second option refresh unavailable, keeping latest price: %s", e)

    if refresh_ok:
        bot_state["last_live_price_update"] = now.isoformat()
    if changed:
        bot_state["last_update"] = now.isoformat()

def bot_tick():
    global bot_state
    if not bot_state["running"]:
        return
    reset_daily_metrics_if_due()
    mode = bot_state.get("mode", "paper")
    market_timestamp = None

    if mode == "live":
        try:
            price = get_live_nifty_price()
            stored_spot = get_signal_spot_history()
            real_prices = stored_spot["close"].tail(199).tolist() if stored_spot is not None else price_history[-199:]
            real_prices.append(price)
            price_history.clear()
            price_history.extend(real_prices)
            if stored_spot is not None and not stored_spot.empty:
                market_timestamp = stored_spot.iloc[-1]["timestamp"]
        except Exception as e:
            logger.warning("Live Dhan NIFTY price unavailable, using stored/simulated price: %s", e)
            stored_spot = get_signal_spot_history()
            if stored_spot is not None:
                real_prices = stored_spot["close"].tail(200).tolist()
                price_history.clear()
                price_history.extend(real_prices)
                price = round(float(real_prices[-1]), 2)
                market_timestamp = stored_spot.iloc[-1]["timestamp"]
            else:
                price = simulate_price_tick()
    else:
        stored_spot = get_signal_spot_history()
        if stored_spot is not None:
            real_prices = stored_spot["close"].tail(200).tolist()
            price_history.clear()
            price_history.extend(real_prices)
            price = round(float(real_prices[-1]), 2)
            market_timestamp = stored_spot.iloc[-1]["timestamp"]
        else:
            price = simulate_price_tick()

    bot_state["nifty_price"] = price
    bot_state["last_update"] = datetime.datetime.now().isoformat()

    signals = compute_signals(price_history)
    bot_state["signals"] = signals

    blocked = get_blocked_reason()
    bot_state["blocked_reason"] = blocked

    pos = bot_state["open_position"]

    # ── Manage open position ──
    if pos:
        try:
            broker_position = find_dhan_position_for_open_position(pos)
            if broker_position:
                apply_broker_position_snapshot(pos, broker_position, datetime.datetime.now())
                curr_premium = round(safe_float(pos.get("current_price"), pos["entry_price"]) or pos["entry_price"], 2)
            else:
                snapshot = bot_state.get("market_snapshot")
                fast_price, latest_snapshot, snapshot_prefix = get_fast_position_snapshot_price(pos)
                contract = None
                if snapshot and safe_float(snapshot.get("prices", {}).get(str(pos.get("security_id") or "").strip())) is not None:
                    curr_premium = round(safe_float(snapshot.get("prices", {}).get(str(pos.get("security_id") or "").strip())) or pos["entry_price"], 2)
                    pos["pnl_source"] = "Live market snapshot"
                elif fast_price is not None:
                    curr_premium = fast_price
                    pos["pnl_source"] = "Fast option snapshot"
                    if latest_snapshot:
                        pos["option_snapshot_timestamp"] = latest_snapshot.get("timestamp")
                        pos["option_snapshot_prefix"] = snapshot_prefix
                else:
                    contract, curr_premium = get_position_market_price(
                        pos,
                        mode=mode,
                        valuation_timestamp=market_timestamp,
                    )
                    pos["pnl_source"] = "Live LTP" if pos.get("security_id") else "Stored option candle"
                if contract is not None:
                    pos["security_id"] = str(contract["SEM_SMST_SECURITY_ID"])
                    pos["expiry"] = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat()
        except Exception as e:
            logger.warning("%s option premium unavailable, keeping previous price: %s", mode.capitalize(), e)
            curr_premium = round(pos.get("current_price", pos["entry_price"]), 2)
        unrealized = round((curr_premium - pos["entry_price"]) * pos["qty"], 2)
        if pos.get("pnl_source") == "Dhan positions":
            unrealized = round(safe_float(pos.get("unrealized"), unrealized) or unrealized, 2)
        pct_chg = (curr_premium - pos["entry_price"]) / pos["entry_price"] * 100

        risk_profile = {
            "strategy_mode": str(pos.get("strategy_mode") or config.get("strategy_mode", "scalping") or "scalping").strip().lower(),
            "sl_pct": normalize_percent_setting(
                pos.get("sl_pct"),
                get_risk_profile(config, pos.get("strategy_mode"))["sl_pct"],
            ),
            "tp_pct": normalize_percent_setting(
                pos.get("tp_pct"),
                get_risk_profile(config, pos.get("strategy_mode"))["tp_pct"],
            ),
            "trailing_sl_pct": normalize_percent_setting(
                pos.get("trailing_sl_pct"),
                get_risk_profile(config, pos.get("strategy_mode"))["trailing_sl_pct"],
            ),
            "trailing_activation_pct": normalize_percent_setting(
                pos.get("trailing_activation_pct"),
                get_risk_profile(config, pos.get("strategy_mode"))["trailing_activation_pct"],
            ),
        }
        sl_pct  = risk_profile["sl_pct"]
        tp_pct  = risk_profile["tp_pct"]
        tsl_pct = risk_profile["trailing_sl_pct"]

        peak_price = max(
            safe_float(pos.get("peak_price")) or pos["entry_price"],
            curr_premium,
        )
        refresh_open_position_risk_prices(bot_state["open_position"], risk_profile, curr_premium)

        exit_reason = None
        super_order_snapshot = {}
        super_exit_leg = None
        if mode == "live" and pos.get("super_order_id"):
            try:
                super_order_snapshot = get_live_super_order_snapshot(pos.get("super_order_id"))
                super_exit_leg = get_triggered_super_order_leg(super_order_snapshot)
                super_status = str(super_order_snapshot.get("orderStatus", "")).upper()
                bot_state["open_position"]["super_order_status"] = super_status
                bot_state["open_position"]["super_order_snapshot"] = super_order_snapshot
                if super_exit_leg:
                    leg_name = str(super_exit_leg.get("legName", "SUPER_ORDER")).upper()
                    leg_price = safe_float(super_exit_leg.get("price"))
                    if leg_price and leg_price > 0:
                        curr_premium = round(leg_price, 2)
                    exit_reason = "Super order target hit" if leg_name == "TARGET_LEG" else "Super order stop loss hit"
                elif super_status in ("CLOSED",):
                    exit_reason = "Super order closed"
            except Exception as e:
                logger.warning("Could not refresh live super order %s: %s", pos.get("super_order_id"), e)

        broker_managed_live_exit = mode == "live" and pos.get("super_order_id")
        local_trailing_exit_allowed = (
            not broker_managed_live_exit or
            (
                risk_profile["strategy_mode"] == "scalping" and
                risk_profile.get("trailing_activation_pct", 0) > 0 and
                tsl_pct > 0
            )
        )
        if not exit_reason and not broker_managed_live_exit and pct_chg <= -sl_pct:
            exit_reason = f"Stop loss hit ({sl_pct}%)"
        elif not exit_reason and not broker_managed_live_exit and pct_chg >= tp_pct:
            exit_reason = f"Target hit ({tp_pct}%)"
        elif not exit_reason and local_trailing_exit_allowed and is_trailing_stop_active(pos["entry_price"], peak_price, risk_profile):
            trailing_stop_price = peak_price * (1 - tsl_pct / 100)
            bot_state["open_position"]["trailing_stop_price"] = round(trailing_stop_price, 2)
            if curr_premium <= trailing_stop_price:
                exit_reason = f"Trailing stop hit ({tsl_pct}%)"
        elif not exit_reason and blocked and "force" in str(blocked).lower():
            exit_reason = "Force exit — time"
        elif not exit_reason and blocked and "Expiry" in str(blocked):
            exit_reason = "Expiry day 3 PM force exit"

        if exit_reason:
            exit_order_response = None
            exit_order_id = None
            super_order_completed = (
                mode == "live" and
                pos.get("super_order_id") and
                str(exit_reason).startswith("Super order")
            )
            if mode == "live" and not super_order_completed:
                try:
                    tag = f"niftybot-exit-{int(time.time())}"
                    exit_order_response, exit_order_id = place_live_market_order(
                        pos.get("security_id"),
                        "SELL",
                        pos["qty"],
                        tag,
                    )
                    fill_price, order_status, order_snapshot = get_live_order_fill_price(exit_order_id, curr_premium)
                    curr_premium = fill_price
                    cancel_live_super_exit_legs(pos.get("super_order_id"))
                    logger.info("[LIVE] SELL %s %s qty=%s order_id=%s status=%s",
                                pos["option_type"], pos["strike"], pos["qty"], exit_order_id, order_status)
                except Exception as e:
                    bot_state["blocked_reason"] = f"Live exit order failed: {e}"
                    logger.error(bot_state["blocked_reason"])
                    return
            pnl = round((curr_premium - pos["entry_price"]) * pos["qty"] - 40, 2)
            bot_state["today_pnl"]   = round(bot_state["today_pnl"]  + pnl, 2)
            bot_state["total_pnl"]   = round(bot_state["total_pnl"]  + pnl, 2)
            bot_state["portfolio"]   = round(bot_state["portfolio"]   + pnl, 2)
            bot_state["total_trades"] += 1
            bot_state["trades_today"] += 1
            if pnl > 0:
                bot_state["wins"] += 1
            add_trade("EXIT", pos["option_type"], pos["strike"],
                      pos["entry_price"], curr_premium, pos["qty"], pnl, exit_reason, {
                      "security_id": pos.get("security_id"),
                      "entry_order_id": pos.get("entry_order_id"),
                      "super_order_id": pos.get("super_order_id"),
                      "super_order_snapshot": super_order_snapshot,
                      "exit_order_id": exit_order_id,
                      "exit_order_response": exit_order_response,
                      "strategy_mode": risk_profile["strategy_mode"],
                      "sl_pct": risk_profile["sl_pct"],
                      "tp_pct": risk_profile["tp_pct"],
                      "trailing_sl_pct": risk_profile["trailing_sl_pct"],
                      "trailing_activation_pct": risk_profile["trailing_activation_pct"],
                  })
            bot_state["open_position"] = None
            mark_trade_exit_cooldown()
            logger.info(f"[BOT] EXIT {pos['option_type']} {pos['strike']} pnl=₹{pnl} reason={exit_reason}")
        else:
            bot_state["open_position"]["current_price"] = curr_premium
            bot_state["open_position"]["unrealized"]    = unrealized
            apply_risk_profile(bot_state["open_position"], risk_profile)

    # ── Check for new entry ──
    elif not blocked and signals.get("selected") in ("bullish", "bearish"):
        opt_cfg = config.get("option_type", "AUTO")
        if opt_cfg == "CE":
            option_type = "CE"
        elif opt_cfg == "PE":
            option_type = "PE"
        else:
            option_type = "CE" if signals["selected"] == "bullish" else "PE"

        atm_strike = get_atm_strike(price)
        try:
            strike_type = config.get("strike_type", "ATM")
            if mode == "live":
                strike = get_selected_strike(atm_strike, option_type, strike_type)
                contract, premium = get_live_option_contract_and_price(datetime.date.today(), strike, option_type)
                security_id = str(contract["SEM_SMST_SECURITY_ID"])
            else:
                trade_date = parse_iso_date(market_timestamp, fallback=datetime.date.today())
                strike = get_selected_strike(atm_strike, option_type, strike_type)
                if trade_date == datetime.date.today() and get_dhan():
                    contract, premium = get_live_option_contract_and_price(
                        trade_date,
                        strike,
                        option_type,
                    )
                    security_id = str(contract["SEM_SMST_SECURITY_ID"])
                else:
                    contract, premium = get_paper_option_contract_and_price(
                        trade_date,
                        strike,
                        option_type,
                        as_of_timestamp=market_timestamp,
                    )
                    security_id = str(contract["SEM_SMST_SECURITY_ID"])
                if trade_date == datetime.date.today() and security_id:
                    try:
                        premium = round(get_live_dhan_ltp("NSE_FNO", security_id), 2)
                    except Exception as e:
                        logger.warning(
                            "Paper entry using stored %s %s premium because live Dhan LTP failed: %s",
                            strike,
                            option_type,
                            e,
                        )
            expiry = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat()
        except Exception as e:
            bot_state["blocked_reason"] = f"{mode.capitalize()} option premium unavailable: {e}"
            logger.warning(bot_state["blocked_reason"])
            return
        lot_size = int(config.get("lot_size", 65) or 65)
        available_capital, capital_source = get_position_sizing_capital(
            mode,
            bot_state.get("portfolio", config.get("initial_capital", 10000)),
        )
        affordable_lots, qty, per_lot_cost = calculate_position_size(
            available_capital,
            premium,
            lot_size,
        )
        if affordable_lots <= 0 or qty <= 0:
            bot_state["blocked_reason"] = (
                f"Insufficient capital for 1 lot at premium ₹{premium} "
                f"(need about ₹{per_lot_cost:,.2f})"
            )
            return
        logger.info(
            "Sizing %s lots / %s qty from %s %.2f at premium %.2f, lot size %s.",
            affordable_lots,
            qty,
            capital_source,
            available_capital,
            premium,
            lot_size,
        )

        entry_order_response = None
        entry_order_id = None
        entry_order_status = None
        super_order_prices = {}
        strategy_mode = str(config.get("strategy_mode", "scalping") or "scalping").strip().lower()
        entry_risk_profile = get_risk_profile(config, strategy_mode)
        if mode == "live":
            try:
                tag = f"niftybot-entry-{int(time.time())}"
                entry_order_response, entry_order_id, super_order_prices = place_live_super_order(
                    security_id,
                    qty,
                    premium,
                    tag,
                    entry_risk_profile,
                )
                entry_order_status = get_dhan_response_data(entry_order_response).get("orderStatus")
                logger.info("[LIVE] SUPER BUY %s %s qty=%s order_id=%s target=%s stop=%s trail=%s status=%s",
                            option_type, strike, qty, entry_order_id,
                            super_order_prices.get("target_price"),
                            super_order_prices.get("stop_loss_price"),
                            super_order_prices.get("trailing_jump"),
                            entry_order_status)
            except Exception as e:
                bot_state["blocked_reason"] = f"Live super order failed: {e}"
                logger.error(bot_state["blocked_reason"])
                return

        bot_state["open_position"] = {
            "option_type": option_type,
            "strike": strike,
            "security_id": security_id,
            "expiry": expiry,
            "entry_price": premium,
            "current_price": premium,
            "peak_price": premium,
            "qty": qty,
            "lots": affordable_lots,
            "lot_size": lot_size,
            "sizing_capital": available_capital,
            "sizing_capital_source": capital_source,
            "unrealized": 0.0,
            "entry_time": datetime.datetime.now().isoformat(),
            "entry_order_id": entry_order_id,
            "entry_order_status": entry_order_status,
            "entry_order_response": entry_order_response,
            "super_order_id": entry_order_id,
            "super_order_prices": super_order_prices,
            "broker_position_updated_at": datetime.datetime.now().isoformat(),
            "strategy_mode": entry_risk_profile["strategy_mode"],
            "sl_pct": entry_risk_profile["sl_pct"],
            "tp_pct": entry_risk_profile["tp_pct"],
            "trailing_sl_pct": entry_risk_profile["trailing_sl_pct"],
            "trailing_activation_pct": entry_risk_profile["trailing_activation_pct"],
        }
        try:
            refresh_open_position_risk_prices(
                bot_state["open_position"],
                entry_risk_profile,
                premium,
            )
        except Exception:
            pass
        add_trade("ENTRY", option_type, strike, premium, None, qty, 0,
                  f"Signal: {signals['selected']} ({signals.get('selected_source', 'classic')})", {
                      "security_id": security_id,
                      "entry_order_id": entry_order_id,
                      "super_order_id": entry_order_id,
                      "super_order_prices": super_order_prices,
                      "strategy_mode": entry_risk_profile["strategy_mode"],
                      "sl_pct": entry_risk_profile["sl_pct"],
                      "tp_pct": entry_risk_profile["tp_pct"],
                      "trailing_sl_pct": entry_risk_profile["trailing_sl_pct"],
                      "trailing_activation_pct": entry_risk_profile["trailing_activation_pct"],
                      "entry_order_response": entry_order_response,
                  })
        logger.info(f"[BOT] ENTRY {option_type} {strike} @ ₹{premium}")

    bot_state["status"] = "running"

def bot_loop():
    interval = config.get("candle_interval", 5)
    while bot_state["running"]:
        try:
            bot_tick()
        except Exception as e:
            logger.error(f"Bot tick error: {e}")
        if bot_state.get("mode") == "live":
            time.sleep(get_live_price_poll_interval_seconds())
        else:
            time.sleep(seconds_until_next_interval_bar(interval))

def load_spot_archive(start_date, end_date):
    if not os.path.exists(DHAN_SPOT_5M_FILE):
        return pd.DataFrame()
    frame = pd.read_csv(DHAN_SPOT_5M_FILE)
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    frame = frame.dropna(subset=["timestamp"]).sort_values("timestamp")
    mask = (
        (frame["timestamp"].dt.date >= start_date) &
        (frame["timestamp"].dt.date <= end_date)
    )
    return frame.loc[mask].reset_index(drop=True)

def load_option_archive(contract):
    global option_archive_cache
    path = contract_archive_path(contract)
    security_id = str(contract["SEM_SMST_SECURITY_ID"])
    mtime = os.path.getmtime(path) if os.path.exists(path) else None
    cached = option_archive_cache.get(security_id)
    if cached and cached.get("mtime") == mtime:
        return cached["frame"]
    if not os.path.exists(path):
        option_archive_cache[security_id] = {"mtime": None, "frame": pd.DataFrame()}
        return pd.DataFrame()
    frame = pd.read_csv(path)
    if "timestamp" not in frame.columns and len(frame.columns) >= 6:
        first_col = frame.columns[0]
        if str(first_col).lower().startswith("unnamed"):
            frame = frame.rename(columns={first_col: "timestamp"})
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    frame = frame.dropna(subset=["timestamp"]).sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last")
    frame = frame.reset_index(drop=True)
    option_archive_cache[security_id] = {"mtime": mtime, "frame": frame.set_index("timestamp", drop=False)}
    return option_archive_cache[security_id]["frame"]

def get_option_row(option_cache, contract, timestamp):
    security_id = str(contract["SEM_SMST_SECURITY_ID"])
    if security_id not in option_cache:
        frame = load_option_archive(contract)
        option_cache[security_id] = frame if not frame.empty else pd.DataFrame()
    frame = option_cache[security_id]
    if frame.empty:
        return None
    if timestamp in frame.index:
        row = frame.loc[timestamp]
    else:
        try:
            idx = frame.index.get_indexer([timestamp], method="nearest", tolerance=pd.Timedelta(minutes=1))[0]
        except Exception:
            idx = -1
        if idx < 0:
            return None
        row = frame.iloc[idx]
    if isinstance(row, pd.DataFrame):
        row = row.iloc[-1]
    return row

def build_enriched_atm_rows(frame):
    option_cache = {}
    contract_cache = {}
    enriched_rows = []

    def add_option_snapshot(enriched, trade_date, timestamp, strike, option_type, prefix):
        strike = safe_float(strike)
        if strike is None:
            return
        cache_key = (trade_date.isoformat(), strike, option_type)
        if cache_key not in contract_cache:
            contract_cache[cache_key] = lookup_nifty_option_contract(trade_date, strike, option_type)
        contract = contract_cache[cache_key]
        if contract is None:
            return

        enriched[f"{prefix}_symbol"] = contract.get("SEM_TRADING_SYMBOL")
        enriched[f"{prefix}_security_id"] = str(contract.get("SEM_SMST_SECURITY_ID"))
        enriched[f"{prefix}_strike"] = int(round(strike))
        enriched[f"{prefix}_expiry"] = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat()

        option_row = get_option_row(option_cache, contract, timestamp)
        if option_row is None:
            return

        for col in ["open", "high", "low", "close", "volume"]:
            value = safe_float(option_row.get(col))
            if value is not None:
                enriched[f"{prefix}_{col}"] = value

    for _, row in frame.iterrows():
        timestamp = row["timestamp"]
        trade_date = timestamp.date()
        close_price = safe_float(row.get("close"))
        strike = safe_float(row.get("atm_strike"))
        if strike is None and close_price is not None:
            strike = get_atm_strike(close_price)

        enriched = row.to_dict()
        enriched["timestamp"] = timestamp.strftime("%Y-%m-%d %H:%M:%S")

        if strike is None:
            enriched_rows.append(enriched)
            continue

        strike = int(round(strike))
        enriched["atm_strike"] = strike

        for option_type, prefix in (("CE", "ce"), ("PE", "pe")):
            add_option_snapshot(enriched, trade_date, timestamp, strike, option_type, prefix)
        add_option_snapshot(enriched, trade_date, timestamp, strike - 50, "CE", "itm_ce")
        add_option_snapshot(enriched, trade_date, timestamp, strike + 50, "PE", "itm_pe")
        add_option_snapshot(enriched, trade_date, timestamp, strike + 50, "CE", "otm_ce")
        add_option_snapshot(enriched, trade_date, timestamp, strike - 50, "PE", "otm_pe")

        enriched_rows.append(enriched)

    return enriched_rows

def run_option_archive_backtest(params):
    bt_cfg = dict(config)
    for key in (
        "lot_size",
        "strike_type",
        "force_exit",
        "rsi_period",
        "rsi_overbought",
        "rsi_oversold",
        "ma_fast",
        "ma_slow",
        "breakout_bars",
        "strategy_mode",
        "pullback_lookback_bars",
        "pullback_ema_buffer_pct",
        "scalping_lookback_bars",
        "scalping_ema_buffer_pct",
        "scalping_sl_pct",
        "scalping_tp_pct",
        "scalping_trailing_sl_pct",
        "scalping_trailing_activation_pct",
        "scalping_cooldown_seconds",
        "signal_logic",
        "use_breakout",
        "use_rsi",
        "use_ma",
    ):
        if key in params and params.get(key) not in (None, ""):
            bt_cfg[key] = params.get(key)

    capital = params.get("capital", 100000)
    brokerage = params.get("brokerage", 20)
    from_date = parse_iso_date(params.get("from_date"), datetime.date.today())
    to_date = parse_iso_date(params.get("to_date"), datetime.date.today())
    max_daily_loss_pct = params.get("max_daily_loss_pct", bt_cfg.get("max_daily_loss_pct", 10))
    bt_risk_cfg = get_risk_profile(bt_cfg, bt_cfg.get("strategy_mode"))
    sl_pct = bt_risk_cfg["sl_pct"] / 100
    tp_pct = bt_risk_cfg["tp_pct"] / 100
    trailing_sl_pct = bt_risk_cfg["trailing_sl_pct"] / 100
    lot_size = bt_cfg.get("lot_size", 65)
    entry_start_h, entry_start_m = map(int, str(bt_cfg.get("entry_start", "09:30")).split(":"))
    entry_end_h, entry_end_m = map(int, str(bt_cfg.get("entry_end", "15:00")).split(":"))
    entry_start_time = datetime.time(entry_start_h, entry_start_m)
    entry_end_time = datetime.time(entry_end_h, entry_end_m)
    force_exit = bt_cfg.get("force_exit", "15:15")
    force_h, force_m = map(int, force_exit.split(":"))
    force_exit_time = datetime.time(force_h, force_m)
    cooldown_seconds = (
        max(0, int(safe_float(bt_cfg.get("scalping_cooldown_seconds"), 120) or 0))
        if str(bt_cfg.get("strategy_mode", "scalping") or "scalping").strip().lower() == "scalping"
        else 0
    )

    warmup_days = max(10, int(bt_cfg.get("backtest_warmup_days", 10) or 10))
    spot_df = load_spot_archive(from_date - datetime.timedelta(days=warmup_days), to_date)
    if spot_df.empty:
        return {
            "error": "No stored Dhan 5-minute spot data available for the selected range. Keep the collector running after enabling Dhan Data APIs."
        }

    option_cache = {}
    close_history = []
    equity = capital
    equity_curve = [capital]
    trades_list = []
    wins = 0
    position = None
    last_exit_ts = None
    daily_pnl = {}
    daily_start_capital = {}
    warmup = max(bt_cfg.get("ma_slow", 21), bt_cfg.get("breakout_bars", 20), bt_cfg.get("rsi_period", 14)) + 1

    for idx in range(len(spot_df) - 1):
        bar = spot_df.iloc[idx]
        next_bar = spot_df.iloc[idx + 1]
        bar_ts = bar["timestamp"]
        next_ts = next_bar["timestamp"]
        close_history.append(float(bar["close"]))
        if len(close_history) > 200:
            close_history.pop(0)

        if position is not None:
            opt_row = get_option_row(option_cache, position["contract"], bar_ts)
            if opt_row is not None:
                curr_option_price = round(safe_float(opt_row["close"], position["entry_price"]) or position["entry_price"], 2)
                peak_price = max(position.get("peak_price", position["entry_price"]), curr_option_price)
                stop_price = position["entry_price"] * (1 - sl_pct)
                target_price = position["entry_price"] * (1 + tp_pct)
                trailing_stop_price = (
                    peak_price * (1 - trailing_sl_pct)
                    if is_trailing_stop_active(position["entry_price"], peak_price, bt_risk_cfg)
                    else None
                )
                exit_price = None
                exit_reason = None

                if curr_option_price <= stop_price:
                    exit_price = curr_option_price
                    exit_reason = "Stop loss hit"
                elif curr_option_price >= target_price:
                    exit_price = curr_option_price
                    exit_reason = "Target hit"
                elif trailing_stop_price is not None and curr_option_price <= trailing_stop_price:
                    exit_price = curr_option_price
                    exit_reason = "Trailing stop hit"
                elif bar_ts.time() >= force_exit_time:
                    exit_price = curr_option_price
                    exit_reason = "Force exit"
                elif idx == len(spot_df) - 2:
                    exit_price = curr_option_price
                    exit_reason = "End of data"

                if exit_price is not None:
                    pnl = round((exit_price - position["entry_price"]) * position["qty"] - brokerage * 2, 2)
                    exit_day = bar_ts.date()
                    daily_pnl[exit_day] = round(daily_pnl.get(exit_day, 0.0) + pnl, 2)
                    equity += pnl
                    equity_curve.append(round(equity, 2))
                    if pnl > 0:
                        wins += 1
                    trades_list.append({
                        "date": bar_ts.strftime("%d %b %Y %H:%M"),
                        "option_type": position["option_type"],
                        "strike": position["strike"],
                        "entry": round(position["entry_price"], 2),
                        "exit": exit_price,
                        "qty": position["qty"],
                        "pnl": pnl,
                        "reason": exit_reason,
                        "spot_entry": round(position["spot_entry"], 2),
                        "spot_close": round(safe_float(bar["close"]), 2),
                        "signal": position["signal"],
                        "strategy_mode": position.get("strategy_mode"),
                        "sl_pct": position.get("sl_pct"),
                        "tp_pct": position.get("tp_pct"),
                        "trailing_sl_pct": position.get("trailing_sl_pct"),
                        "trailing_activation_pct": position.get("trailing_activation_pct"),
                    })
                    position = None
                    last_exit_ts = bar_ts
                else:
                    position["peak_price"] = peak_price

        if position is not None or len(close_history) < warmup:
            continue

        signals = compute_signals(close_history, bt_cfg)
        combined = signals.get("selected", signals.get("combined"))
        if combined not in ("bullish", "bearish"):
            continue

        trade_date = next_ts.date()
        if trade_date < from_date or trade_date > to_date:
            continue
        if next_ts.time() < entry_start_time or next_ts.time() >= entry_end_time:
            continue
        if last_exit_ts is not None and cooldown_seconds > 0:
            if (next_ts - last_exit_ts).total_seconds() < cooldown_seconds:
                continue
        day_capital = daily_start_capital.setdefault(trade_date, round(equity, 2))
        max_daily_loss_amount = calculate_daily_loss_limit_amount(day_capital, max_daily_loss_pct)
        if daily_pnl.get(trade_date, 0.0) <= -max_daily_loss_amount:
            continue
        atm_strike = get_atm_strike(float(next_bar["open"]))
        option_type = "CE" if combined == "bullish" else "PE"
        strike = get_selected_strike(atm_strike, option_type, bt_cfg.get("strike_type", "ATM"))
        contract = lookup_nifty_option_contract(trade_date, strike, option_type)
        if contract is None:
            continue

        opt_row = get_option_row(option_cache, contract, next_ts)
        if opt_row is None:
            continue

        entry_price = safe_float(opt_row["open"])
        if entry_price is None or entry_price <= 0:
            continue

        affordable_lots, qty, per_lot_cost = calculate_position_size(
            equity,
            entry_price,
            lot_size,
            brokerage=brokerage,
        )
        if affordable_lots <= 0:
            continue

        position = {
            "contract": contract,
            "option_type": option_type,
            "strike": strike,
            "entry_price": entry_price,
            "entry_time": next_ts,
            "spot_entry": float(next_bar["open"]),
            "lots": affordable_lots,
            "qty": qty,
            "peak_price": entry_price,
            "signal": combined,
            "strategy_mode": bt_risk_cfg["strategy_mode"],
            "sl_pct": bt_risk_cfg["sl_pct"],
            "tp_pct": bt_risk_cfg["tp_pct"],
            "trailing_sl_pct": bt_risk_cfg["trailing_sl_pct"],
            "trailing_activation_pct": bt_risk_cfg["trailing_activation_pct"],
        }

    n = len(trades_list)
    if n == 0:
        return {
            "error": "No trades generated from the stored Dhan ATM option archive. This can also happen when the selected capital is too small to afford even one lot."
        }

    total_pnl = round(equity - capital, 2)
    win_rate = round(wins / n * 100, 1)
    avg_pnl = round(total_pnl / n, 2)
    pnl_series = [t["pnl"] for t in trades_list]

    peak = capital
    max_dd = 0
    cur = capital
    for trade in trades_list:
        cur += trade["pnl"]
        peak = max(peak, cur)
        dd = (cur - peak) / peak * 100
        max_dd = min(max_dd, dd)

    import statistics
    if len(pnl_series) > 1:
        mean_r = statistics.mean(pnl_series)
        std_r = statistics.stdev(pnl_series)
        sharpe = round((mean_r / std_r) * (252 ** 0.5) / 10, 2) if std_r > 0 else 0
    else:
        sharpe = 0

    return {
        "total_pnl": total_pnl,
        "win_rate": win_rate,
        "total_trades": n,
        "returned_trades": len(trades_list),
        "trades_truncated": False,
        "wins": wins,
        "losses": n - wins,
        "max_drawdown": round(max_dd, 2),
        "sharpe": sharpe,
        "avg_pnl": avg_pnl,
        "final_capital": round(equity, 2),
        "equity_curve": equity_curve,
        "pnl_series": pnl_series[-50:],
        "trades": trades_list,
        "data_source": DHAN_DATA_DIR,
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "config_used": {
            "sl_pct": params.get("sl_pct", bt_cfg.get("sl_pct")),
            "tp_pct": params.get("tp_pct", bt_cfg.get("tp_pct")),
            "trailing_sl_pct": params.get("trailing_sl_pct", bt_cfg.get("trailing_sl_pct")),
            "max_daily_loss_pct": params.get("max_daily_loss_pct", bt_cfg.get("max_daily_loss_pct")),
            "strike_type": bt_cfg.get("strike_type"),
            "rsi_period": bt_cfg.get("rsi_period"),
            "rsi_overbought": bt_cfg.get("rsi_overbought"),
            "rsi_oversold": bt_cfg.get("rsi_oversold"),
            "ma_fast": bt_cfg.get("ma_fast"),
            "ma_slow": bt_cfg.get("ma_slow"),
            "breakout_bars": bt_cfg.get("breakout_bars"),
            "signal_logic": bt_cfg.get("signal_logic"),
            "strategy_mode": bt_cfg.get("strategy_mode"),
            "pullback_lookback_bars": bt_cfg.get("pullback_lookback_bars"),
            "pullback_ema_buffer_pct": bt_cfg.get("pullback_ema_buffer_pct"),
            "scalping_trailing_activation_pct": bt_cfg.get("scalping_trailing_activation_pct"),
            "scalping_cooldown_seconds": bt_cfg.get("scalping_cooldown_seconds"),
            "use_breakout": bt_cfg.get("use_breakout"),
            "use_rsi": bt_cfg.get("use_rsi"),
            "use_ma": bt_cfg.get("use_ma"),
        },
    }

# ─────────────────────────────────────────
# Backtest engine
# ─────────────────────────────────────────
def run_backtest_engine(params):
    from_date = parse_iso_date(params.get("from_date"), datetime.date.today())
    to_date = parse_iso_date(params.get("to_date"), datetime.date.today())
    if from_date > to_date:
        return {"error": "From date must be on or before To date."}
    return run_option_archive_backtest(params)

# ─────────────────────────────────────────
# API routes
# ─────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/state")
def api_state():
    # Ensure metrics reflect the persisted trade log (journal) so both
    # the dashboard `today_pnl` and the journal view (from /api/trades)
    # remain in sync. Load trades and restore metrics before returning.
    load_trades()
    restore_bot_metrics_from_trades()
    reset_daily_metrics_if_due()
    refresh_live_open_position_prices(force=False)
    return jsonify(bot_state)

@app.route("/api/dhan/status")
def api_dhan_status():
    return jsonify({
        "collector": collector_state,
        "token": get_dhan_status(),
    })

def build_live_option_candle_dashboard_rows(interval_minutes=3, trade_date=None):
    path = LIVE_OPTION_CANDLES_3M_FILE if int(interval_minutes) == 3 else LIVE_OPTION_CANDLES_5M_FILE
    if not os.path.exists(path):
        return path, []

    try:
        frame = pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return path, []
    if frame.empty or "timestamp" not in frame.columns:
        return path, []

    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    frame = frame.dropna(subset=["timestamp"]).sort_values("timestamp")
    if frame.empty:
        return path, []
    if trade_date is not None:
        frame = frame.loc[frame["timestamp"].dt.date == trade_date]
        if frame.empty:
            return path, []
    selected_expiry = get_configured_nifty_expiry(datetime.date.today())
    if selected_expiry is not None and "expiry" in frame.columns:
        frame = frame.loc[frame["expiry"].astype(str).eq(selected_expiry.isoformat())]
        if frame.empty:
            return path, []
    frame["_input_order"] = range(len(frame))
    frame = frame.sort_values(["timestamp", "_input_order"]).drop_duplicates(
        subset=["timestamp", "label", "option_type"],
        keep="last",
    )

    prefix_by_leg = {
        ("ATM", "CE"): "ce",
        ("ATM", "PE"): "pe",
        ("1_ITM", "CE"): "itm_ce",
        ("1_ITM", "PE"): "itm_pe",
        ("1_OTM", "CE"): "otm_ce",
        ("1_OTM", "PE"): "otm_pe",
    }
    rows_by_ts = {}

    for _, item in frame.iterrows():
        timestamp = item["timestamp"]
        ts_key = timestamp.strftime("%Y-%m-%d %H:%M:%S")
        label = str(item.get("label") or "").strip().upper()
        option_type = str(item.get("option_type") or "").strip().upper()
        prefix = prefix_by_leg.get((label, option_type))
        if not prefix:
            continue

        row = rows_by_ts.setdefault(ts_key, {
            "timestamp": ts_key,
            "close": safe_float(item.get("nifty_price")),
            "atm_strike": safe_float(item.get("atm_strike")),
            "interval_minutes": int(interval_minutes),
        })
        nifty_price = safe_float(item.get("nifty_price"))
        atm_strike = safe_float(item.get("atm_strike"))
        if nifty_price is not None:
            row["close"] = nifty_price
        if atm_strike is not None:
            row["atm_strike"] = int(round(atm_strike))

        row[f"{prefix}_symbol"] = item.get("trading_symbol")
        row[f"{prefix}_security_id"] = str(item.get("security_id") or "")
        row[f"{prefix}_strike"] = int(round(safe_float(item.get("strike"), 0) or 0))
        row[f"{prefix}_expiry"] = item.get("expiry")
        for col in ["open", "high", "low", "close"]:
            value = safe_float(item.get(col))
            if value is not None:
                row[f"{prefix}_{col}"] = value

    rows = [rows_by_ts[key] for key in sorted(rows_by_ts)]
    return path, rows

@app.route("/api/data/atm")
def api_atm_data():
    limit = min(int(request.args.get("limit", 100)), 200)
    page = max(1, int(request.args.get("page", 1)))
    page_size = min(max(1, int(request.args.get("page_size", 20))), 100)
    interval = int(safe_float(request.args.get("interval"), 5) or 5)
    requested_date = parse_iso_date(request.args.get("date"), fallback=None)

    if interval == 3:
        path, live_rows = build_live_option_candle_dashboard_rows(3, trade_date=requested_date)
        if not live_rows:
            date_msg = f" for {requested_date.isoformat()}" if requested_date else ""
            return jsonify({"ok": False, "rows": [], "msg": f"No stored live 3-minute option candles found{date_msg} yet."})

        total_rows = len(live_rows)
        total_pages = max(1, (total_rows + page_size - 1) // page_size)
        page = min(page, total_pages)
        page_end = max(total_rows - ((page - 1) * page_size), 0)
        page_start = max(page_end - page_size, 0)
        page_rows = live_rows[page_start:page_end]
        latest = live_rows[-1] if live_rows else None
        return jsonify({
            "ok": True,
            "rows": live_rows[-limit:],
            "page_rows": page_rows,
            "count": total_rows,
            "file": path,
            "interval_minutes": 3,
            "date": requested_date.isoformat() if requested_date else None,
            "latest": latest,
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total_rows": total_rows,
                "total_pages": total_pages,
                "has_prev": page > 1,
                "has_next": page < total_pages,
            },
        })

    path = DATA_ATM_5M_FILE if os.path.exists(DATA_ATM_5M_FILE) else ATM_SPOT_5M_FILE
    if not os.path.exists(path):
        return jsonify({"ok": False, "rows": [], "msg": "No stored ATM 5-minute data found yet."})

    df = pd.read_csv(path)
    if df.empty:
        return jsonify({"ok": False, "rows": [], "msg": "ATM 5-minute data file is empty."})

    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
        df = df.dropna(subset=["timestamp"]).sort_values("timestamp")
    close_series = df["close"] if "close" in df.columns else pd.Series([None] * len(df), index=df.index)
    if "atm_strike" not in df.columns:
        df["atm_strike"] = [resolve_atm_strike(None, close) for close in close_series]
    else:
        df["atm_strike"] = [resolve_atm_strike(atm, close) for atm, close in zip(df["atm_strike"], close_series)]

    total_rows = len(df)
    total_pages = max(1, (total_rows + page_size - 1) // page_size)
    page = min(page, total_pages)
    page_end = max(total_rows - ((page - 1) * page_size), 0)
    page_start = max(page_end - page_size, 0)

    rows = df.tail(limit).to_dict(orient="records")
    page_rows = build_enriched_atm_rows(df.iloc[page_start:page_end].copy())
    latest_rows = build_enriched_atm_rows(df.tail(1).copy())
    latest = latest_rows[-1] if latest_rows else (rows[-1] if rows else None)
    return jsonify({
        "ok": True,
        "rows": rows,
        "page_rows": page_rows,
        "count": total_rows,
        "file": path,
        "latest": latest,
        "pagination": {
            "page": page,
            "page_size": page_size,
            "total_rows": total_rows,
            "total_pages": total_pages,
            "has_prev": page > 1,
            "has_next": page < total_pages,
        },
    })

@app.route("/api/trades")
def api_trades():
    limit = int(request.args.get("limit", 50))
    if not trade_log:
        load_trades()
    return jsonify(trade_log[:limit])

@app.route("/api/nifty/expiries")
def api_nifty_expiries():
    limit = max(2, int(request.args.get("limit", 10) or 10))
    today = datetime.date.today()
    source = "security_master"
    try:
        ensure_dhan_security_master(force_refresh=True)
        expiries = get_security_master_nifty_expiries(today, limit=limit)
        source = "security_master_refreshed"
    except Exception as e:
        logger.warning("Could not refresh security master expiries, using fallback expiry list: %s", e)
        source = "fallback"
        expiries = get_next_nifty_expiries(today, limit=limit)
    expiries = sorted(set(expiries))[:limit]
    selected = pd.to_datetime(config.get("selected_expiry"), errors="coerce")
    selected_value = selected.date().isoformat() if (
        pd.notna(selected) and selected.date() in expiries
    ) else (expiries[0].isoformat() if expiries else "")
    return jsonify({
        "ok": True,
        "source": source,
        "selected_expiry": selected_value,
        "expiries": [
            {
                "value": expiry.isoformat(),
                "label": expiry.strftime("%d %b %Y").upper(),
                "days_to_expiry": (expiry - today).days,
            }
            for expiry in expiries
        ],
    })

@app.route("/api/config", methods=["GET"])
def api_config_get():
    return jsonify(config)

@app.route("/api/config", methods=["POST"])
def api_config_post():
    global dhan, latest_live_market_snapshot, latest_live_market_snapshot_at
    data = request.get_json()
    if "max_daily_loss_pct" in data:
        data["max_daily_loss_pct"] = min(MAX_DAILY_LOSS_PCT, max(0, int(safe_float(data.get("max_daily_loss_pct"), 10) or 10)))
    if "sl_pct" in data:
        data["sl_pct"] = normalize_percent_setting(data.get("sl_pct"), config.get("sl_pct", 12), 0.0, 100.0)
    if "tp_pct" in data:
        data["tp_pct"] = normalize_percent_setting(data.get("tp_pct"), config.get("tp_pct", 24), 0.0, 500.0)
    if "trailing_sl_pct" in data:
        data["trailing_sl_pct"] = normalize_percent_setting(data.get("trailing_sl_pct"), config.get("trailing_sl_pct", 2), 0.0, 100.0)
    if "scalping_sl_pct" in data:
        data["scalping_sl_pct"] = normalize_percent_setting(data.get("scalping_sl_pct"), config.get("scalping_sl_pct", 2), 0.0, 100.0)
    if "scalping_tp_pct" in data:
        data["scalping_tp_pct"] = normalize_percent_setting(data.get("scalping_tp_pct"), config.get("scalping_tp_pct", 7), 0.0, 500.0)
    if "scalping_trailing_sl_pct" in data:
        data["scalping_trailing_sl_pct"] = normalize_percent_setting(data.get("scalping_trailing_sl_pct"), config.get("scalping_trailing_sl_pct", 2), 0.0, 100.0)
    if "scalping_trailing_activation_pct" in data:
        data["scalping_trailing_activation_pct"] = normalize_percent_setting(data.get("scalping_trailing_activation_pct"), config.get("scalping_trailing_activation_pct", 0), 0.0, 500.0)
    if "scalping_cooldown_seconds" in data:
        data["scalping_cooldown_seconds"] = max(0, int(safe_float(data.get("scalping_cooldown_seconds"), config.get("scalping_cooldown_seconds", 120)) or 0))
    if "live_price_poll_interval_seconds" in data:
        data["live_price_poll_interval_seconds"] = max(1, int(safe_float(data.get("live_price_poll_interval_seconds"), 5) or 5))
    if "selected_expiry" in data:
        selected_expiry = pd.to_datetime(data.get("selected_expiry"), errors="coerce")
        if pd.notna(selected_expiry):
            selected_date = selected_expiry.date()
            if selected_date < datetime.date.today():
                return jsonify({
                    "ok": False,
                    "msg": f"Selected expiry {selected_date.isoformat()} is in the past.",
                }), 400
            try:
                ensure_dhan_security_master(force_refresh=True)
                get_nifty_option_master()
            except Exception as e:
                return jsonify({
                    "ok": False,
                    "msg": f"Could not refresh Dhan contracts to validate selected expiry: {e}",
                }), 400
            if not has_nifty_option_contracts_for_expiry(selected_date):
                return jsonify({
                    "ok": False,
                    "msg": f"Selected expiry {selected_date.isoformat()} is not available in the current Dhan NIFTY option master.",
                }), 400
            data["selected_expiry"] = selected_date.isoformat()
        else:
            data["selected_expiry"] = ""
    credentials_changed = any(k in data for k in ("dhan_client_id", "dhan_access_token"))
    expiry_changed = "selected_expiry" in data and data.get("selected_expiry") != config.get("selected_expiry")
    config.update(data)
    save_config()
    if credentials_changed:
        dhan = None
    if expiry_changed:
        latest_live_market_snapshot = None
        latest_live_market_snapshot_at = None
        bot_state["market_snapshot"] = None
        bot_state["market_snapshot_updated_at"] = None
    return jsonify({"ok": True, "config": config})

@app.route("/api/test_connection")
def api_test_connection():
    try:
        dhan = get_dhan()
        if not dhan:
            return jsonify({"ok": False, "msg": "Dhan credentials not set or access token expired"})
        limits = dhan.get_fund_limits()
        if isinstance(limits, dict) and (
            limits.get("status") == "success" or
            "dhanClientId" in limits or
            "availabelBalance" in limits
        ):
            account_balance = extract_account_balance(limits)
            return jsonify({
                "ok": True,
                "msg": "Connected to Dhan",
                "data": limits.get("data", limits),
                "account_balance": account_balance,
                "available_margin": extract_available_margin(limits),
                "token": get_dhan_status(),
            })
        return jsonify({"ok": False, "msg": "Connection failed", "data": limits})
    except Exception as e:
        return jsonify({"ok": False, "msg": str(e)})

@app.route("/api/bot/start", methods=["POST"])
def api_bot_start():
    data = request.get_json() or {}
    mode = data.get("mode", "paper")
    if not start_bot(mode=mode):
        return jsonify({"ok": False, "msg": "Bot already running"})
    return jsonify({"ok": True})

@app.route("/api/bot/stop", methods=["POST"])
def api_bot_stop():
    # Force-close any open position
    if bot_state["open_position"]:
        pos = bot_state["open_position"]
        exit_price = pos.get("current_price", pos["entry_price"])
        exit_order_response = None
        exit_order_id = None
        if bot_state.get("mode") == "live":
            try:
                tag = f"niftybot-stop-{int(time.time())}"
                exit_order_response, exit_order_id = place_live_market_order(
                    pos.get("security_id"),
                    "SELL",
                    pos["qty"],
                    tag,
                )
                exit_price, order_status, order_snapshot = get_live_order_fill_price(exit_order_id, exit_price)
                logger.info("[LIVE] SELL on stop %s %s qty=%s order_id=%s status=%s",
                            pos["option_type"], pos["strike"], pos["qty"], exit_order_id, order_status)
            except Exception as e:
                bot_state["blocked_reason"] = f"Live stop/exit order failed: {e}"
                logger.error(bot_state["blocked_reason"])
                bot_state["running"] = True
                bot_state["status"] = "running"
                return jsonify({"ok": False, "msg": bot_state["blocked_reason"]})
        pnl = round((exit_price - pos["entry_price"]) * pos["qty"], 2)
        bot_state["today_pnl"]   = round(bot_state["today_pnl"] + pnl, 2)
        bot_state["total_pnl"]   = round(bot_state["total_pnl"] + pnl, 2)
        add_trade("EXIT", pos["option_type"], pos["strike"],
                  pos["entry_price"], exit_price,
                  pos["qty"], pnl, "Bot stopped by user", {
                      "security_id": pos.get("security_id"),
                      "entry_order_id": pos.get("entry_order_id"),
                      "exit_order_id": exit_order_id,
                      "exit_order_response": exit_order_response,
                      "strategy_mode": pos.get("strategy_mode"),
                      "sl_pct": pos.get("sl_pct"),
                      "tp_pct": pos.get("tp_pct"),
                      "trailing_sl_pct": pos.get("trailing_sl_pct"),
                      "trailing_activation_pct": pos.get("trailing_activation_pct"),
                  })
        bot_state["open_position"] = None
        mark_trade_exit_cooldown()
    bot_state["running"] = False
    bot_state["status"]  = "idle"
    logger.info("Bot stopped")
    return jsonify({"ok": True})

@app.route("/api/bot/reset", methods=["POST"])
def api_bot_reset():
    config["paper_reset_at"] = datetime.datetime.now().isoformat()
    save_config()
    reset_bot_state()
    return jsonify({
        "ok": True,
        "portfolio": bot_state["portfolio"],
        "paper_reset_at": config["paper_reset_at"],
    })

@app.route("/api/backtest", methods=["POST"])
def api_backtest():
    global bt_results
    params = request.get_json() or {}
    for key in (
        "sl_pct",
        "tp_pct",
        "trailing_sl_pct",
        "max_daily_loss_pct",
        "lots",
        "rsi_period",
        "rsi_overbought",
        "rsi_oversold",
        "ma_fast",
        "ma_slow",
        "breakout_bars",
        "strategy_mode",
        "pullback_lookback_bars",
        "pullback_ema_buffer_pct",
        "scalping_lookback_bars",
        "scalping_ema_buffer_pct",
        "scalping_sl_pct",
        "scalping_tp_pct",
        "scalping_trailing_sl_pct",
        "scalping_trailing_activation_pct",
        "scalping_cooldown_seconds",
        "signal_logic",
        "use_breakout",
        "use_rsi",
        "use_ma",
    ):
        if key not in params or params.get(key) in (None, ""):
            params[key] = config.get(key)
    params["max_daily_loss_pct"] = min(MAX_DAILY_LOSS_PCT, max(0, int(safe_float(params.get("max_daily_loss_pct"), 10) or 10)))
    if "capital" not in params or params.get("capital") in (None, ""):
        params["capital"] = config.get("initial_capital", 10000)
    bt_results = run_backtest_engine(params)
    return jsonify(bt_results)

@app.route("/api/backtest/results")
def api_bt_results():
    return jsonify(bt_results)

if __name__ == "__main__":
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(LOGS_DIR, exist_ok=True)
    os.makedirs(DHAN_DATA_DIR, exist_ok=True)
    os.makedirs(DHAN_OPTIONS_DIR, exist_ok=True)
    load_config()
    load_trades()
    restore_bot_metrics_from_trades()
    restore_open_position_from_trades()
    restore_last_trade_exit_from_trades()
    prefetch_nifty_history()
    prefetch_intraday_spot_history()
    prefetch_dhan_option_master()
    start_dhan_token_renewer()
    start_daily_reset_scheduler()
    start_dhan_data_collector()
    start_option_chain_collector()
    auto_start_bot_at_configured_time()
    print("\n" + "="*55)
    print("  Nifty Options Algo Bot — Server starting")
    print("  Dashboard: http://localhost:5000")
    print("="*55 + "\n")
    app.run(
        debug=os.getenv("FLASK_DEBUG", "0").strip().lower() in {"1", "true", "yes"},
        host=os.getenv("ALGO_NIFTY_HOST", "127.0.0.1"),
        port=int(os.getenv("ALGO_NIFTY_PORT", "5000")),
        use_reloader=False,
    )

