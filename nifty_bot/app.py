"""
Nifty Options Algo Trading Bot — Flask Server
Run: python app.py
"""
from flask import Flask, render_template, jsonify, request
from flask_cors import CORS
import threading, time, datetime, json, os, random, logging, base64, requests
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
CORS(app)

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
        "ema_5_39": {"signal": "neutral", "reason": "waiting", "trend": "neutral", "entry_type": None},
        "scalp_5s": {"signal": "neutral", "reason": "waiting", "entry_type": None},
        "combined": "neutral",
        "selected": "neutral",
        "selected_source": "ema_5_39",
        "strategy_mode": "ema_5_39",
    },
    "last_update": None,
    "last_live_price_update": None,
    "last_daily_reset_date": None,
    "last_entry_signal_key": None,
    "blocked_reason": None
}

trade_log   = []    # paper/live trades for 3/5-minute strategies
scalp_trade_log = [] # paper/live trades for 5-second scalp strategy
bt_results  = {}    # last backtest result
config      = {}    # strategy config
dhan        = None  # Dhan API instance
security_master_df = None
ltp_rate_limit_until = {}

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
LOG_FILE    = os.path.join(LOGS_DIR, "trades.json")
SCALP_LOG_FILE = os.path.join(LOGS_DIR, "trades_scalp_5s.json")
HISTORICAL_DATA_FILE = os.path.join(DATA_DIR, "nifty_50_daily.csv")
DHAN_DATA_DIR = os.path.join(DATA_DIR, "dhan")
DHAN_SECURITY_MASTER_FILE = os.path.join(DHAN_DATA_DIR, "security_id_list.csv")
DHAN_SPOT_3M_FILE = os.path.join(DHAN_DATA_DIR, "nifty_spot_3m.csv")
ATM_SPOT_3M_FILE = os.path.join(DHAN_DATA_DIR, "nifty_atm_3m.csv")
DHAN_SPOT_5M_FILE = os.path.join(DHAN_DATA_DIR, "nifty_spot_5m.csv")
ATM_SPOT_5M_FILE = os.path.join(DHAN_DATA_DIR, "nifty_atm_5m.csv")
DHAN_OPTIONS_DIR = os.path.join(DHAN_DATA_DIR, "options")
DATA_SPOT_3M_FILE = os.path.join(DATA_DIR, "nifty_spot_3m.csv")
DATA_ATM_3M_FILE = os.path.join(DATA_DIR, "nifty_atm_3m.csv")
DATA_SPOT_5M_FILE = os.path.join(DATA_DIR, "nifty_spot_5m.csv")
DATA_ATM_5M_FILE = os.path.join(DATA_DIR, "nifty_atm_5m.csv")
JOURNAL_DAILY_CSV_FILE = os.path.join(DATA_DIR, "trading_journal_daily.csv")
DHAN_RENEW_URL = "https://api.dhan.co/v2/RenewToken"
TOKEN_RENEWAL_BUFFER_SECONDS = 120

DEFAULT_CONFIG = {
    "underlying": "NIFTY 50",
    "expiry": "weekly",
    "strike_type": "ATM",
    "lots": 1,
    "lot_size": 65,
    "option_type": "AUTO",
    "sl_pct": 12,
    "tp_pct": 24,
    "trailing_sl_pct": 2,
    "max_risk_per_trade_pct": 3,
    "max_daily_loss_pct": 10,
    "rsi_period": 14,
    "rsi_overbought": 65,
    "rsi_oversold": 35,
    "ma_fast": 5,
    "ma_slow": 39,
    "breakout_bars": 30,
    "strategy_mode": "ema_5_39",
    "pullback_lookback_bars": 6,
    "pullback_ema_buffer_pct": 0.5,
    "min_ema_spread_pct": 0.5,
    "scalp_tick_seconds": 5,
    "scalp_continuous_mode": True,
    "scalp_lookback_ticks": 6,
    "scalp_confirm_ticks": 3,
    "scalp_min_trend_points": 0.5,
    "scalp_momentum_points": 12,
    "scalp_breakeven_pct": 3,
    "scalp_stop_loss_pct": 2,
    "scalp_take_profit_pct": 7,
    "scalp_trailing_sl_pct": 1,
    "signal_logic": "AND",
    "entry_start": "09:35",
    "entry_end": "14:30",
    "force_exit": "15:15",
    "candle_interval": 3,
    "use_breakout": True,
    "use_rsi": False,
    "use_ma": True,
    "auto_start_bot_on_launch": True,
    "auto_start_mode": "paper",
    "auto_start_time": "09:15",
    "dhan_client_id": "",
    "dhan_access_token": "",
    "dhan_token_refresh_interval_seconds": 43200,
    "live_order_product_type": "INTRADAY",
    "initial_capital": 10000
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
    config["candle_interval"] = normalize_candle_interval(config.get("candle_interval", 3))
    if "max_daily_loss_pct" not in config:
        legacy_abs = safe_float(config.get("max_daily_loss"))
        config["max_daily_loss_pct"] = 10 if legacy_abs is None else 10
    config.pop("max_daily_loss", None)
    if config.get("dhan_access_token") and last_dhan_token_renewal_at == 0.0:
        last_dhan_token_renewal_at = time.time()
    if config.get("dhan_access_token") and last_dhan_token_renewal_attempt_at == 0.0:
        last_dhan_token_renewal_attempt_at = time.time()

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

def is_scalp_strategy(strategy=None):
    strategy_name = str(strategy if strategy is not None else config.get("strategy_mode", "")).lower()
    return strategy_name in ("scalp_5s", "scalp", "5s_scalp")

def get_strategy_trade_log(strategy=None):
    return scalp_trade_log if is_scalp_strategy(strategy) else trade_log

def get_strategy_log_file(strategy=None):
    return SCALP_LOG_FILE if is_scalp_strategy(strategy) else LOG_FILE

def load_trades():
    global trade_log, scalp_trade_log
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE) as f:
            trade_log = json.load(f)
    else:
        trade_log = []
    if os.path.exists(SCALP_LOG_FILE):
        with open(SCALP_LOG_FILE) as f:
            scalp_trade_log = json.load(f)
    else:
        scalp_trade_log = []

def restore_bot_metrics_from_trades():
    initial_capital = config.get("initial_capital", 10000)
    today = datetime.date.today()
    active_trade_log = get_strategy_trade_log()

    realized_trades = [t for t in active_trade_log if str(t.get("type")) == "EXIT"]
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
    active_trade_log = get_strategy_trade_log()
    realized_trades = [t for t in active_trade_log if str(t.get("type")) == "EXIT"]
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
    active_trade_log = get_strategy_trade_log()
    ordered_trades = sorted(
        [t for t in active_trade_log if isinstance(t, dict)],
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
        "strategy_mode": open_trade.get("strategy_mode"),
        "timeframe": open_trade.get("timeframe"),
        "entry_order_id": open_trade.get("entry_order_id"),
        "entry_order_status": open_trade.get("entry_order_status"),
        "entry_order_response": open_trade.get("entry_order_response"),
        "super_order_id": open_trade.get("super_order_id"),
        "super_order_prices": open_trade.get("super_order_prices") or {},
        "pnl_source": "Restored from trade log",
    }
    logger.info(
        "Restored open %s %s position from trade log entry id=%s.",
        bot_state["open_position"].get("option_type"),
        bot_state["open_position"].get("strike"),
        open_trade.get("id"),
    )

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
    restore_bot_metrics_from_trades()
    restore_open_position_from_trades()
    reset_daily_metrics_if_due()
    bot_state["mode"] = mode
    bot_state["running"] = True
    bot_state["status"] = "starting"
    thread = threading.Thread(target=bot_loop, daemon=True)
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

def save_trades(strategy=None):
    os.makedirs("logs", exist_ok=True)
    log = get_strategy_trade_log(strategy)
    path = get_strategy_log_file(strategy)
    with open(path, "w") as f:
        json.dump(log, f, indent=2)

def build_daily_journal_rows():
    daily = {}
    for source, log in (("normal", trade_log), ("scalp_5s", scalp_trade_log)):
        for trade in log:
            if not isinstance(trade, dict):
                continue
            trade_date = parse_iso_date(str(trade.get("timestamp", ""))[:10], fallback=None)
            if trade_date is None:
                continue
            day_key = trade_date.isoformat()
            bucket = daily.setdefault(day_key, {
                "date": day_key,
                "pnl": 0.0,
                "entries": 0,
                "closed_trades": 0,
                "wins": 0,
                "losses": 0,
                "normal_trades": 0,
                "scalp_5s_trades": 0,
            })
            trade_type = str(trade.get("type", "")).upper()
            if trade_type == "ENTRY":
                bucket["entries"] += 1
            elif trade_type == "EXIT":
                pnl = safe_float(trade.get("pnl"), 0.0) or 0.0
                bucket["pnl"] = round(bucket["pnl"] + pnl, 2)
                bucket["closed_trades"] += 1
                if pnl > 0:
                    bucket["wins"] += 1
                elif pnl < 0:
                    bucket["losses"] += 1
            if source == "scalp_5s":
                bucket["scalp_5s_trades"] += 1
            else:
                bucket["normal_trades"] += 1

    rows = []
    for day_key in sorted(daily):
        row = daily[day_key]
        pnl = safe_float(row.get("pnl"), 0.0) or 0.0
        row["status"] = "profit" if pnl > 0 else "loss" if pnl < 0 else "flat"
        row["total_trades"] = int(row.get("normal_trades", 0) or 0) + int(row.get("scalp_5s_trades", 0) or 0)
        rows.append(row)
    return rows

def sync_daily_journal_csv():
    os.makedirs(DATA_DIR, exist_ok=True)
    rows = build_daily_journal_rows()
    columns = [
        "date", "pnl", "entries", "closed_trades", "wins", "losses",
        "normal_trades", "scalp_5s_trades", "total_trades", "status",
    ]
    frame = pd.DataFrame(rows, columns=columns)
    frame.to_csv(JOURNAL_DAILY_CSV_FILE, index=False)
    return rows

def load_daily_journal_csv():
    if not os.path.exists(JOURNAL_DAILY_CSV_FILE):
        sync_daily_journal_csv()
    if not os.path.exists(JOURNAL_DAILY_CSV_FILE):
        return []
    frame = pd.read_csv(JOURNAL_DAILY_CSV_FILE)
    if frame.empty:
        return []
    for col in ("pnl",):
        if col in frame.columns:
            frame[col] = pd.to_numeric(frame[col], errors="coerce").fillna(0.0)
    for col in ("entries", "closed_trades", "wins", "losses", "normal_trades", "scalp_5s_trades", "total_trades"):
        if col in frame.columns:
            frame[col] = pd.to_numeric(frame[col], errors="coerce").fillna(0).astype(int)
    return frame.to_dict("records")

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
        for interval in OPTION_ARCHIVE_INTERVALS:
            spot_path, atm_path, data_spot_path, data_atm_path = spot_archive_paths(interval)
            spot_df = fetch_yahoo_nifty_intraday_df(period="5d", interval=f"{interval}m")
            atm_df = build_atm_spot_frame(spot_df)
            save_market_data_csv(spot_path, spot_df)
            save_market_data_csv(atm_path, atm_df)
            save_market_data_csv(data_spot_path, spot_df)
            save_market_data_csv(data_atm_path, atm_df)
            logger.info(
                "Cached %s NIFTY %s-minute spot candles to %s",
                len(spot_df),
                interval,
                os.path.abspath(data_spot_path)
            )
    except Exception as e:
        logger.warning("Could not prefetch NIFTY intraday spot history on startup: %s", e)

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

    return "Dhan request failed."

def sanitize_filename(value):
    return "".join(ch if ch.isalnum() else "_" for ch in str(value)).strip("_")

def ensure_dhan_security_master(force_refresh=False):
    global security_master_df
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

    security_master_df = pd.read_csv(DHAN_SECURITY_MASTER_FILE, low_memory=False)
    if "SEM_EXPIRY_DATE" in security_master_df.columns:
        security_master_df["SEM_EXPIRY_DATE"] = pd.to_datetime(
            security_master_df["SEM_EXPIRY_DATE"], errors="coerce"
        )
    return security_master_df

def get_nifty_option_master():
    df = ensure_dhan_security_master()
    mask = (
        df["SEM_EXM_EXCH_ID"].astype(str).eq("NSE") &
        df["SEM_INSTRUMENT_NAME"].astype(str).eq("OPTIDX") &
        df["SEM_TRADING_SYMBOL"].astype(str).str.startswith("NIFTY-", na=False)
    )
    return df.loc[mask].copy()

def get_nearest_nifty_expiry(trade_date):
    options_df = get_nifty_option_master()
    valid = options_df.loc[
        options_df["SEM_EXPIRY_DATE"].notna() &
        (options_df["SEM_EXPIRY_DATE"].dt.date >= trade_date)
    ]
    if valid.empty:
        return None
    return valid["SEM_EXPIRY_DATE"].dt.date.min()

def lookup_nifty_option_contract(trade_date, strike, option_type):
    options_df = get_nifty_option_master()
    expiry_date = get_nearest_nifty_expiry(trade_date)
    if expiry_date is None:
        return None

    matches = options_df.loc[
        (options_df["SEM_EXPIRY_DATE"].dt.date == expiry_date) &
        (options_df["SEM_STRIKE_PRICE"].astype(float) == float(strike)) &
        (options_df["SEM_OPTION_TYPE"].astype(str) == option_type)
    ]
    if matches.empty:
        return None
    return matches.iloc[0].to_dict()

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

    requested_interval = str(interval or "5m").lower()
    yahoo_interval = "1m" if requested_interval == "3m" else interval
    frame = yf.download(
        "^NSEI",
        period=period,
        interval=yahoo_interval,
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
    frame = frame[["timestamp", "open", "high", "low", "close", "volume"]].reset_index(drop=True)
    if requested_interval == "3m":
        frame = (
            frame.set_index("timestamp")
            .resample("3min", origin="start_day")
            .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
            .dropna(subset=["open", "high", "low", "close"])
            .reset_index()
        )
    return frame.reset_index(drop=True)

def build_atm_spot_frame(spot_df):
    frame = spot_df.copy()
    frame["atm_strike"] = frame["close"].apply(get_atm_strike)
    return frame

def fetch_dhan_intraday_df(security_id, exchange_segment, instrument_type, from_date, to_date, interval=5):
    dhan_client = get_dhan()
    if not dhan_client:
        raise RuntimeError("Dhan credentials are not configured.")
    response = dhan_client.intraday_minute_data(
        str(security_id),
        exchange_segment,
        instrument_type,
        from_date.isoformat(),
        to_date.isoformat(),
        interval=interval,
    )
    return normalize_dhan_candles(response)

OPTION_ARCHIVE_INTERVALS = (3, 5)
OPTION_ARCHIVE_STRIKE_TYPES = ("ATM", "1OTM", "2OTM", "1ITM")

def contract_archive_path(contract, interval=3):
    expiry = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).strftime("%Y%m%d")
    symbol = sanitize_filename(contract["SEM_TRADING_SYMBOL"])
    return os.path.join(DHAN_OPTIONS_DIR, f"{contract['SEM_SMST_SECURITY_ID']}_{symbol}_{expiry}_{int(interval)}m.csv")

def fetch_and_store_contract_history(contract, from_date, to_date, interval=3):
    frame = fetch_dhan_intraday_df(
        contract["SEM_SMST_SECURITY_ID"],
        "NSE_FNO",
        "OPTIDX",
        from_date,
        to_date,
        interval=interval,
    )
    path = contract_archive_path(contract, interval=interval)
    save_market_data_csv(path, frame)
    return path, frame

def update_dhan_option_data():
    today = datetime.date.today()
    from_date = today - datetime.timedelta(days=5)
    collector_state["last_run"] = datetime.datetime.now().isoformat()

    spot_frames = {}
    atm_frames = {}
    for interval, spot_path, atm_path, data_spot_path, data_atm_path in (
        (3, DHAN_SPOT_3M_FILE, ATM_SPOT_3M_FILE, DATA_SPOT_3M_FILE, DATA_ATM_3M_FILE),
        (5, DHAN_SPOT_5M_FILE, ATM_SPOT_5M_FILE, DATA_SPOT_5M_FILE, DATA_ATM_5M_FILE),
    ):
        spot_frame = fetch_dhan_intraday_df("13", "IDX_I", "INDEX", from_date, today, interval=interval)
        atm_frame = build_atm_spot_frame(spot_frame)
        save_market_data_csv(spot_path, spot_frame)
        save_market_data_csv(atm_path, atm_frame)
        save_market_data_csv(data_spot_path, spot_frame)
        save_market_data_csv(data_atm_path, atm_frame)
        spot_frames[interval] = spot_frame
        atm_frames[interval] = atm_frame

    spot_df = spot_frames[3]
    atm_df = atm_frames[3]
    expiry_date = get_nearest_nifty_expiry(today)
    if expiry_date is None:
        raise RuntimeError("No upcoming NIFTY expiry found in Dhan security master.")

    contracts = []
    contract_jobs = {}
    atm_strikes = sorted({
        int(x)
        for frame in atm_frames.values()
        for x in frame["atm_strike"].dropna().tolist()
    })
    for atm_strike in atm_strikes:
        for option_type in ["CE", "PE"]:
            for strike_type in OPTION_ARCHIVE_STRIKE_TYPES:
                strike = get_selected_strike(atm_strike, option_type, strike_type)
                contract = lookup_nifty_option_contract(today, strike, option_type)
                if contract is None:
                    logger.warning("Could not map %s %s contract for strike %s from ATM %s", strike_type, option_type, strike, atm_strike)
                    continue
                security_id = str(contract["SEM_SMST_SECURITY_ID"])
                contract_jobs.setdefault(security_id, {
                    "contract": contract,
                    "strike_types": set(),
                })["strike_types"].add(strike_type)

    for job in contract_jobs.values():
        contract = job["contract"]
        for interval in OPTION_ARCHIVE_INTERVALS:
            try:
                path, frame = fetch_and_store_contract_history(contract, from_date, today, interval=interval)
                contracts.append({
                    "option_type": str(contract["SEM_OPTION_TYPE"]),
                    "strike": int(float(contract["SEM_STRIKE_PRICE"])),
                    "strike_types": sorted(job["strike_types"]),
                    "security_id": str(contract["SEM_SMST_SECURITY_ID"]),
                    "expiry": pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat(),
                    "interval": interval,
                    "file": path,
                    "rows": len(frame),
                })
                time.sleep(1.5)
            except Exception as e:
                logger.warning("Could not fetch %s %s %sm history: %s", contract["SEM_STRIKE_PRICE"], contract["SEM_OPTION_TYPE"], interval, e)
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
    latest_spot = None
    latest_rows = 0
    for interval in OPTION_ARCHIVE_INTERVALS:
        spot_path, atm_path, data_spot_path, data_atm_path = spot_archive_paths(interval)
        spot_df = fetch_yahoo_nifty_intraday_df(period="5d", interval=f"{interval}m")
        atm_df = build_atm_spot_frame(spot_df)
        save_market_data_csv(spot_path, spot_df)
        save_market_data_csv(atm_path, atm_df)
        save_market_data_csv(data_spot_path, spot_df)
        save_market_data_csv(data_atm_path, atm_df)
        if interval == normalize_candle_interval():
            latest_spot = safe_float(spot_df.iloc[-1]["close"])
            latest_rows = len(spot_df)
    collector_state.update({
        "last_success": datetime.datetime.now().isoformat(),
        "last_error": None,
        "source": "yahoo",
        "spot_rows": latest_rows,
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
                logger.info("Yahoo fallback collector saved NIFTY 3-minute spot and ATM data")
            except Exception as yahoo_error:
                collector_state["last_error"] = f"Dhan: {e} | Yahoo: {yahoo_error}"
                logger.warning("Yahoo fallback collector skipped: %s", yahoo_error)
        time.sleep(seconds_until_next_interval_bar(3))

def start_dhan_data_collector():
    if collector_state["running"]:
        return
    thread = threading.Thread(target=dhan_data_collector_loop, daemon=True)
    thread.start()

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

    entry_end = config.get("entry_end", "14:30")
    eh, em = map(int, entry_end.split(":"))
    end_t = datetime.time(eh, em)
    if t >= end_t:
        return f"Past entry window ({entry_end})"

    entry_start = config.get("entry_start", "09:35")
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

    return None

# ─────────────────────────────────────────
# Indicator simulation (replace with real Dhan data)
# ─────────────────────────────────────────
price_history = [24150.0]
scalp_tick_history = []
LIVE_PRICE_REFRESH_SECONDS = 5

def append_scalp_tick(price, timestamp=None):
    tick_price = safe_float(price)
    if tick_price is None or tick_price <= 0:
        return
    tick_time = timestamp or datetime.datetime.now()
    if not isinstance(tick_time, datetime.datetime):
        tick_time = pd.to_datetime(tick_time, errors="coerce")
        tick_time = tick_time.to_pydatetime() if pd.notna(tick_time) else datetime.datetime.now()
    if scalp_tick_history and scalp_tick_history[-1]["timestamp"] == tick_time.isoformat():
        scalp_tick_history[-1]["price"] = round(tick_price, 2)
    else:
        scalp_tick_history.append({
            "timestamp": tick_time.isoformat(),
            "price": round(tick_price, 2),
        })
    if len(scalp_tick_history) > 240:
        del scalp_tick_history[:-240]

def normalize_candle_interval(value=None):
    interval = int(safe_float(value if value is not None else config.get("candle_interval", 3), 3) or 3)
    return 5 if interval == 5 else 3

def spot_archive_paths(interval=None):
    interval = normalize_candle_interval(interval)
    if interval == 5:
        return DHAN_SPOT_5M_FILE, ATM_SPOT_5M_FILE, DATA_SPOT_5M_FILE, DATA_ATM_5M_FILE
    return DHAN_SPOT_3M_FILE, ATM_SPOT_3M_FILE, DATA_SPOT_3M_FILE, DATA_ATM_3M_FILE

def selected_atm_path(interval=None):
    _, atm_path, _, data_atm_path = spot_archive_paths(interval)
    return data_atm_path if os.path.exists(data_atm_path) else atm_path

def selected_spot_path(interval=None):
    spot_path, _, data_spot_path, _ = spot_archive_paths(interval)
    return spot_path if os.path.exists(spot_path) else data_spot_path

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

def compute_ema_series(prices, period):
    if not prices:
        return []
    series = []
    k = 2 / (period + 1)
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

def compute_ema_5_39_strategy(candles, cfg=None):
    cfg = cfg or config
    fast_period = int(cfg.get("ma_fast", 5) or 5)
    slow_period = int(cfg.get("ma_slow", 39) or 39)
    buffer_pct = max(0.0, float(cfg.get("pullback_ema_buffer_pct", 0.5) or 0.5))
    buffer = buffer_pct / 100
    result = {
        "signal": "neutral",
        "reason": "waiting",
        "fast_period": fast_period,
        "slow_period": slow_period,
        "ema_buffer_pct": buffer_pct,
        "trend": "neutral",
        "entry_type": None,
    }
    if candles is None or len(candles) < slow_period + 2:
        result["reason"] = f"need at least {slow_period + 2} candles"
        return result

    frame = candles.copy()
    if "timestamp" in frame.columns:
        frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    for col in ["open", "high", "low", "close"]:
        if col not in frame.columns:
            result["reason"] = f"missing {col}"
            return result
        frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame = frame.dropna(subset=["open", "high", "low", "close"]).tail(200)
    if len(frame) < slow_period + 2:
        result["reason"] = f"need at least {slow_period + 2} valid candles"
        return result

    closes = frame["close"].astype(float).tolist()
    fast_series = compute_ema_series(closes, fast_period)
    slow_series = compute_ema_series(closes, slow_period)
    curr_fast, prev_fast = fast_series[-1], fast_series[-2]
    curr_slow, prev_slow = slow_series[-1], slow_series[-2]
    if None in (curr_fast, prev_fast, curr_slow, prev_slow):
        return result

    trend = "bullish" if curr_fast > curr_slow else "bearish" if curr_fast < curr_slow else "neutral"
    result.update({
        "fast": curr_fast,
        "slow": curr_slow,
        "trend": trend,
        "prev_fast": prev_fast,
        "prev_slow": prev_slow,
        "signal_timestamp": frame.iloc[-1]["timestamp"].isoformat() if "timestamp" in frame.columns and pd.notna(frame.iloc[-1]["timestamp"]) else None,
    })

    cross_up = prev_fast <= prev_slow and curr_fast > curr_slow
    cross_down = prev_fast >= prev_slow and curr_fast < curr_slow

    # EMA spread widening filter: only trade crossovers when spread is expanding
    # This avoids false signals in choppy/sideways markets where EMAs flatten
    min_spread_pct = max(0.0, float(cfg.get("min_ema_spread_pct", 0.15) or 0.15))
    prev_spread = abs(prev_fast - prev_slow)
    curr_spread = abs(curr_fast - curr_slow)
    spread_widening = curr_spread > prev_spread * (1 + min_spread_pct / 100)
    result["ema_spread"] = round(curr_spread, 4)
    result["ema_spread_widening"] = bool(spread_widening)

    if cross_up and spread_widening:
        result.update({"signal": "bullish", "reason": "EMA {} crossed above EMA {} (spread widening)".format(fast_period, slow_period), "entry_type": "cross"})
        return result
    if cross_down and spread_widening:
        result.update({"signal": "bearish", "reason": "EMA {} crossed below EMA {} (spread widening)".format(fast_period, slow_period), "entry_type": "cross"})
        return result
    if cross_up or cross_down:
        result["reason"] = "EMA cross ignored — spread not widening (choppy market filter)"

    pullback = frame.iloc[-2]
    confirmation = frame.iloc[-1]
    slow_at_pullback = slow_series[-2]
    if slow_at_pullback is None:
        return result
    touched_slow = (
        float(pullback["low"]) <= slow_at_pullback * (1 + buffer) and
        float(pullback["high"]) >= slow_at_pullback * (1 - buffer)
    )
    pullback_red = float(pullback["close"]) < float(pullback["open"])
    pullback_green = float(pullback["close"]) > float(pullback["open"])
    green_confirmation = float(confirmation["close"]) > float(confirmation["open"])
    red_confirmation = float(confirmation["close"]) < float(confirmation["open"])
    bullish_red_candle_cross = pullback_red and green_confirmation and float(confirmation["close"]) > float(pullback["high"])
    bearish_green_candle_cross = pullback_green and red_confirmation and float(confirmation["close"]) < float(pullback["low"])
    result.update({
        "pullback_touched_ema": bool(touched_slow),
        "pullback_candle": "red" if pullback_red else "green" if pullback_green else "doji",
        "confirmation": "green" if green_confirmation else "red" if red_confirmation else "doji",
        "confirmation_crossed_previous": bool(bullish_red_candle_cross or bearish_green_candle_cross),
    })
    if trend == "bullish" and touched_slow and bullish_red_candle_cross and spread_widening:
        result.update({"signal": "bullish", "reason": "Bull trend pullback touched EMA {}; green candle closed above previous red high (spread widening)".format(slow_period), "entry_type": "pullback_cross"})
    elif trend == "bearish" and touched_slow and bearish_green_candle_cross and spread_widening:
        result.update({"signal": "bearish", "reason": "Bear trend pullback touched EMA {}; red candle closed below previous green low (spread widening)".format(slow_period), "entry_type": "pullback_cross"})
    elif (trend == "bullish" and touched_slow and bullish_red_candle_cross) or (trend == "bearish" and touched_slow and bearish_green_candle_cross):
        result["reason"] = "Pullback signal ignored — spread not widening (choppy market filter)"
    else:
        result["reason"] = "no EMA cross or confirmed pullback candle cross"
    return result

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

def compute_scalp_5s_signal(ticks, cfg=None):
    cfg = cfg or config
    lookback = max(3, int(safe_float(cfg.get("scalp_lookback_ticks"), 6) or 6))
    confirm_ticks = max(2, int(safe_float(cfg.get("scalp_confirm_ticks"), 3) or 3))
    momentum_points = max(1.0, safe_float(cfg.get("scalp_momentum_points"), 12.0) or 12.0)
    min_trend_points = max(0.0, safe_float(cfg.get("scalp_min_trend_points"), 0.5) or 0.5)
    continuous_mode = bool(cfg.get("scalp_continuous_mode", True))
    required = max(lookback + 1, confirm_ticks + 2, 9)
    result = {
        "signal": "neutral",
        "reason": f"waiting for {required} 5-second ticks",
        "entry_type": None,
        "lookback_ticks": lookback,
        "confirm_ticks": confirm_ticks,
        "momentum_points": momentum_points,
        "min_trend_points": min_trend_points,
        "continuous_mode": continuous_mode,
    }
    if not ticks or len(ticks) < required:
        result["tick_count"] = len(ticks or [])
        return result

    recent_ticks = ticks[-max(required, lookback + confirm_ticks + 4):]
    prices = [safe_float(t.get("price")) for t in recent_ticks if isinstance(t, dict)]
    prices = [p for p in prices if p is not None and p > 0]
    if len(prices) < required:
        result["tick_count"] = len(prices)
        return result

    curr = prices[-1]
    momentum = curr - prices[-lookback - 1]
    micro_window = prices[-min(4, len(prices)):]
    micro_move = micro_window[-1] - micro_window[0] if len(micro_window) > 1 else 0.0
    last_delta = prices[-1] - prices[-2] if len(prices) > 1 else 0.0
    confirm_window = prices[-confirm_ticks - 1:]
    deltas = [confirm_window[i] - confirm_window[i - 1] for i in range(1, len(confirm_window))]
    up_confirm = all(delta > 0 for delta in deltas)
    down_confirm = all(delta < 0 for delta in deltas)
    fast = compute_ema(prices[-8:], min(3, len(prices[-8:])))
    slow = compute_ema(prices[-16:], min(8, len(prices[-16:])))
    prior_momentum = prices[-confirm_ticks - 1] - prices[-lookback - confirm_ticks - 1] if len(prices) > lookback + confirm_ticks else 0.0
    accelerating_up = momentum > abs(prior_momentum) * 0.75
    accelerating_down = abs(momentum) > abs(prior_momentum) * 0.75
    last_tick = recent_ticks[-1] if isinstance(recent_ticks[-1], dict) else {}

    result.update({
        "current": round(curr, 2),
        "fast": round(fast, 2),
        "slow": round(slow, 2),
        "momentum": round(momentum, 2),
        "micro_move": round(micro_move, 2),
        "last_delta": round(last_delta, 2),
        "prior_momentum": round(prior_momentum, 2),
        "tick_count": len(prices),
        "signal_timestamp": last_tick.get("timestamp"),
    })

    if momentum >= momentum_points and up_confirm and fast >= slow and accelerating_up:
        result.update({
            "signal": "bullish",
            "reason": f"5s bullish momentum: +{momentum:.1f} NIFTY points with {confirm_ticks} rising ticks",
            "entry_type": "momentum_burst",
        })
    elif momentum <= -momentum_points and down_confirm and fast <= slow and accelerating_down:
        result.update({
            "signal": "bearish",
            "reason": f"5s bearish momentum: {momentum:.1f} NIFTY points with {confirm_ticks} falling ticks",
            "entry_type": "momentum_burst",
        })
    elif continuous_mode and fast > slow and micro_move >= min_trend_points:
        result.update({
            "signal": "bullish",
            "reason": f"Continuous 5s bullish micro-trend: fast {fast:.1f} > slow {slow:.1f}, micro move {micro_move:.1f} pts",
            "entry_type": "continuous_micro_trend",
        })
    elif continuous_mode and fast < slow and micro_move <= -min_trend_points:
        result.update({
            "signal": "bearish",
            "reason": f"Continuous 5s bearish micro-trend: fast {fast:.1f} < slow {slow:.1f}, micro move {micro_move:.1f} pts",
            "entry_type": "continuous_micro_trend",
        })
    else:
        result["reason"] = (
            f"No clean 5s momentum burst. Move {momentum:.1f} pts; "
            f"need +/-{momentum_points:.1f} with directional confirmation"
            + (f"; continuous mode needs +/-{min_trend_points:.1f} micro-trend pts" if continuous_mode else "")
        )
    return result

def compute_signals(prices, cfg=None, candles=None, scalp_ticks=None):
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

    active = []
    if cfg.get("use_rsi",       True): active.append(rsi_sig)
    if cfg.get("use_ma",        True): active.append(ma_sig)
    if cfg.get("use_breakout",  True): active.append(bo_sig)

    logic  = cfg.get("signal_logic", "2of3")
    bulls  = active.count("bullish")
    bears  = active.count("bearish")
    n      = len(active)
    if logic == "AND":
        combined = "bullish" if bulls == n else "bearish" if bears == n else "neutral"
    elif logic == "OR":
        combined = "bullish" if bulls >= 1 else "bearish" if bears >= 1 else "neutral"
    else:   # 2of3
        combined = "bullish" if bulls >= 2 else "bearish" if bears >= 2 else "neutral"

    ema_5_39 = compute_ema_5_39_strategy(candles, cfg) if candles is not None else {
        "signal": "neutral",
        "reason": "no candle data",
        "fast_period": int(cfg.get("ma_fast", 5) or 5),
        "slow_period": int(cfg.get("ma_slow", 39) or 39),
        "ema_buffer_pct": float(cfg.get("pullback_ema_buffer_pct", 0.5) or 0.5),
        "trend": "neutral",
        "entry_type": None,
    }
    scalp_5s = compute_scalp_5s_signal(scalp_ticks or [], cfg)

    strategy_mode = str(cfg.get("strategy_mode", "ema_5_39") or "ema_5_39").lower()
    if strategy_mode in ("ema_5_39", "ema539", "ema"):
        selected = ema_5_39["signal"]
        selected_source = "ema_5_39"
    elif strategy_mode in ("scalp_5s", "scalp", "5s_scalp"):
        selected = scalp_5s["signal"]
        selected_source = "scalp_5s"
    elif strategy_mode == "pullback":
        selected = pull_sig
        selected_source = "pullback"
    else:
        selected = combined
        selected_source = "classic"

    return {
        "rsi":      {"value": rsi_val, "signal": rsi_sig},
        "ma":       {"fast": ema_fast, "slow": ema_slow, "signal": ma_sig},
        "breakout": {"high": round(bo_high,2), "low": round(bo_low,2), "signal": bo_sig},
        "pullback": pullback,
        "ema_5_39": ema_5_39,
        "scalp_5s": scalp_5s,
        "combined": combined,
        "selected": selected,
        "selected_source": selected_source,
        "strategy_mode": strategy_mode,
    }

# ─────────────────────────────────────────
# Paper trading engine
# ─────────────────────────────────────────
def add_trade(trade_type, option_type, strike, entry_price, exit_price, qty, pnl, reason, extra=None):
    lot_size = int(safe_float(config.get("lot_size"), 65) or 65)
    lots = int(qty // lot_size) if qty and lot_size else 0
    strategy_mode = None
    if isinstance(extra, dict):
        strategy_mode = extra.get("strategy_mode")
    strategy_mode = strategy_mode or config.get("strategy_mode")
    target_log = get_strategy_trade_log(strategy_mode)
    entry = {
        "id": len(target_log) + 1,
        "timestamp": datetime.datetime.now().isoformat(),
        "type": trade_type,
        "option_type": option_type,
        "strike": strike,
        "entry_price": entry_price,
        "exit_price": exit_price,
        "qty": qty,
        "lots": lots,
        "lot_size": lot_size,
        "pnl": round(pnl, 2),
        "reason": reason,
        "mode": bot_state["mode"],
        "strategy_mode": "scalp_5s" if is_scalp_strategy(strategy_mode) else str(strategy_mode or "classic"),
        "timeframe": "5sec" if is_scalp_strategy(strategy_mode) else f"{normalize_candle_interval(config.get('candle_interval'))}min",
    }
    if isinstance(extra, dict):
        entry.update(extra)
    target_log.insert(0, entry)
    save_trades(strategy_mode)
    sync_daily_journal_csv()
    return entry

def get_atm_strike(price):
    return round(price / 50) * 50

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
    path = selected_atm_path()
    if not os.path.exists(path):
        return None
    frame = pd.read_csv(path)
    if frame.empty or "close" not in frame.columns:
        return None
    frame["timestamp"] = pd.to_datetime(frame.get("timestamp"), errors="coerce")
    frame["close"] = pd.to_numeric(frame["close"], errors="coerce")
    frame = frame.dropna(subset=["timestamp", "close"]).sort_values("timestamp")
    return frame if not frame.empty else None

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

def get_live_option_contract_and_price(trade_date, strike, option_type):
    contract = lookup_nifty_option_contract(trade_date, strike, option_type)
    if contract is None:
        raise RuntimeError(f"Could not map live {option_type} contract for strike {strike}.")
    security_id = str(contract["SEM_SMST_SECURITY_ID"])
    try:
        premium = round(get_live_dhan_ltp("NSE_FNO", security_id), 2)
    except Exception as e:
        archived = load_option_archive(contract)
        if archived.empty:
            raise
        premium = round(float(archived.iloc[-1]["close"]), 2)
        logger.warning("Using latest stored %s %s premium because live Dhan LTP failed: %s", strike, option_type, e)
    return contract, premium

def get_archived_option_row(contract, trade_date=None, as_of_timestamp=None, interval=None):
    archived = load_option_archive(contract, interval=interval)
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

def get_paper_option_contract_and_price(trade_date, strike, option_type, as_of_timestamp=None, interval=None):
    contract = lookup_nifty_option_contract(trade_date, strike, option_type)
    if contract is None:
        raise RuntimeError(f"Could not map paper {option_type} contract for strike {strike}.")

    opt_row = get_archived_option_row(
        contract,
        trade_date=trade_date,
        as_of_timestamp=as_of_timestamp,
        interval=interval,
    )
    if opt_row is None:
        raise RuntimeError(
            f"No stored option candle found for paper {option_type} {strike} "
            f"on {trade_date.isoformat()} up to {as_of_timestamp}."
        )

    premium = round(float(opt_row["close"]), 2)
    return contract, premium

def get_position_market_price(position, mode="paper", valuation_timestamp=None):
    candle_ts = pd.to_datetime(valuation_timestamp, errors="coerce")
    trade_date = candle_ts.date() if pd.notna(candle_ts) else datetime.date.today()
    strike = position["strike"]
    option_type = position["option_type"]

    contract = None
    should_try_live = bool(position.get("security_id")) and (
        mode == "live" or trade_date == datetime.date.today()
    )
    if should_try_live:
        try:
            premium = round(get_live_dhan_ltp("NSE_FNO", position["security_id"]), 2)
            return contract, premium
        except Exception as e:
            logger.warning("Live Dhan LTP failed for open %s %s %s: %s", strike, option_type, position.get("security_id"), e)

    contract = lookup_nifty_option_contract(trade_date, strike, option_type)
    if contract is None:
        raise RuntimeError(f"Could not map contract for open {option_type} {strike}.")

    opt_row = get_archived_option_row(
        contract,
        trade_date=trade_date,
        as_of_timestamp=valuation_timestamp,
    )
    if opt_row is None:
        raise RuntimeError(
            f"No stored option candle found for open {option_type} {strike} "
            f"on {trade_date.isoformat()} up to {valuation_timestamp}."
        )

    premium = round(float(opt_row["close"]), 2)
    return contract, premium

def calculate_position_size(capital, premium, lot_size, brokerage=20, sl_pct=None, cfg=None):
    """Calculate the maximum full-lot position that capital can buy."""
    available_capital = safe_float(capital, 0.0) or 0.0
    option_premium = safe_float(premium)
    per_lot_size = int(safe_float(lot_size, 0) or 0)

    if available_capital <= 0 or option_premium is None or option_premium <= 0 or per_lot_size <= 0:
        return 0, 0, 0.0

    per_lot_cost = option_premium * per_lot_size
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
    pct = max(0.0, safe_float(loss_pct, 0.0) or 0.0)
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

def calculate_super_order_prices(entry_price):
    entry = round(float(entry_price), 2)
    if str(config.get("strategy_mode", "")).lower() in ("scalp_5s", "scalp", "5s_scalp"):
        sl_pct = safe_float(config.get("scalp_stop_loss_pct"), 2.0) or 2.0
        tp_pct = safe_float(config.get("scalp_take_profit_pct"), 7.0) or 7.0
        trailing_pct = safe_float(config.get("scalp_trailing_sl_pct"), 1.0) or 1.0
    else:
        sl_pct = safe_float(config.get("sl_pct", 10), 10.0) or 10.0
        tp_pct = safe_float(config.get("tp_pct", 50), 50.0) or 50.0
        trailing_pct = safe_float(config.get("trailing_sl_pct", 0), 0.0) or 0.0

    target_price = round(entry * (1 + tp_pct / 100), 2)
    stop_loss_price = round(entry * (1 - sl_pct / 100), 2)
    trailing_jump = round(entry * trailing_pct / 100, 2) if trailing_pct > 0 else 0.0
    return target_price, stop_loss_price, trailing_jump

def place_live_super_order(security_id, quantity, entry_price, tag):
    dhan_client = get_dhan()
    if not dhan_client:
        raise RuntimeError("Dhan credentials are not configured.")
    if not security_id:
        raise RuntimeError("Cannot place live super order without security_id.")
    qty = int(quantity or 0)
    if qty <= 0:
        raise RuntimeError("Cannot place live super order with zero quantity.")

    target_price, stop_loss_price, trailing_jump = calculate_super_order_prices(entry_price)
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
    if clear_trades:
        logger.warning("Trade log clear requested during reset, but trade history is preserved by policy.")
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
        "portfolio": config.get("initial_capital", 10000),
        "last_update": None,
        "last_live_price_update": None,
        "last_daily_reset_date": None,
        "last_entry_signal_key": None,
    })

def refresh_live_open_position_prices(force=False):
    if not bot_state.get("running") and not bot_state.get("open_position"):
        return
    pos = bot_state.get("open_position") or {}
    can_refresh_live = (
        bot_state.get("mode") == "live" or
        bool(pos.get("security_id"))
    )
    if not can_refresh_live:
        return

    now = datetime.datetime.now()
    last_refresh = bot_state.get("last_live_price_update")
    if not force and last_refresh:
        try:
            elapsed = (now - datetime.datetime.fromisoformat(last_refresh)).total_seconds()
            if elapsed < LIVE_PRICE_REFRESH_SECONDS:
                return
        except Exception:
            pass

    changed = False
    try:
        live_nifty = get_live_nifty_price()
        if safe_float(bot_state.get("nifty_price")) != live_nifty:
            bot_state["nifty_price"] = live_nifty
            changed = True
        append_scalp_tick(live_nifty, now)
    except Exception as e:
        logger.warning("Live 5-second NIFTY refresh unavailable: %s", e)

    pos = bot_state.get("open_position")
    if pos:
        try:
            broker_position = find_dhan_position_for_open_position(pos)
            if broker_position:
                apply_broker_position_snapshot(pos, broker_position, now)
            else:
                contract, curr_premium = get_position_market_price(pos, mode=bot_state.get("mode", "paper"))
                if contract is not None:
                    pos["security_id"] = str(contract["SEM_SMST_SECURITY_ID"])
                    pos["expiry"] = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat()
                unrealized = round((curr_premium - pos["entry_price"]) * pos["qty"], 2)
                pos["current_price"] = curr_premium
                pos["unrealized"] = unrealized
                pos["pnl_source"] = "Live LTP"
                pos["broker_position_updated_at"] = now.isoformat()
            changed = True
        except Exception as e:
            logger.warning("Live 5-second option refresh unavailable, keeping latest paper price: %s", e)

    bot_state["last_live_price_update"] = now.isoformat()
    if changed:
        bot_state["last_update"] = now.isoformat()

def bot_tick():
    global bot_state
    if not bot_state["running"]:
        return
    reset_daily_metrics_if_due()
    mode = bot_state.get("mode", "paper")
    scalp_mode = is_scalp_strategy(config.get("strategy_mode"))
    market_timestamp = None
    signal_candles = None

    if mode == "live":
        try:
            price = get_live_nifty_price()
            stored_spot = get_stored_spot_history()
            if stored_spot is not None and not stored_spot.empty:
                signal_candles = stored_spot.tail(200).copy()
                real_prices = signal_candles["close"].tolist()
                price_history.clear()
                price_history.extend(real_prices)
                market_timestamp = stored_spot.iloc[-1]["timestamp"]
            else:
                real_prices = price_history[-199:]
                real_prices.append(price)
                price_history.clear()
                price_history.extend(real_prices)
        except Exception as e:
            logger.warning("Live Dhan NIFTY price unavailable, using stored/simulated price: %s", e)
            stored_spot = get_stored_spot_history()
            if stored_spot is not None:
                signal_candles = stored_spot.tail(200).copy()
                real_prices = signal_candles["close"].tolist()
                price_history.clear()
                price_history.extend(real_prices)
                price = round(float(real_prices[-1]), 2)
                market_timestamp = stored_spot.iloc[-1]["timestamp"]
            else:
                price = simulate_price_tick()
    else:
        stored_spot = get_stored_spot_history()
        if scalp_mode and get_dhan():
            try:
                price = get_live_nifty_price()
                real_prices = price_history[-199:]
                real_prices.append(price)
                price_history.clear()
                price_history.extend(real_prices)
                market_timestamp = datetime.datetime.now()
                if stored_spot is not None and not stored_spot.empty:
                    signal_candles = stored_spot.tail(200).copy()
            except Exception as e:
                logger.warning("Paper scalp live NIFTY tick unavailable, using stored/simulated price: %s", e)
                if stored_spot is not None:
                    signal_candles = stored_spot.tail(200).copy()
                    real_prices = signal_candles["close"].tolist()
                    price_history.clear()
                    price_history.extend(real_prices)
                    price = round(float(real_prices[-1]), 2)
                    market_timestamp = stored_spot.iloc[-1]["timestamp"]
                else:
                    price = simulate_price_tick()
        elif stored_spot is not None:
            signal_candles = stored_spot.tail(200).copy()
            real_prices = signal_candles["close"].tolist()
            price_history.clear()
            price_history.extend(real_prices)
            price = round(float(real_prices[-1]), 2)
            market_timestamp = stored_spot.iloc[-1]["timestamp"]
        else:
            price = simulate_price_tick()

    bot_state["nifty_price"] = price
    bot_state["last_update"] = datetime.datetime.now().isoformat()
    append_scalp_tick(price)

    signals = compute_signals(price_history, candles=signal_candles, scalp_ticks=scalp_tick_history)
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
                contract, curr_premium = get_position_market_price(
                    pos,
                    mode=mode,
                    valuation_timestamp=market_timestamp,
                )
                if contract is not None:
                    pos["security_id"] = str(contract["SEM_SMST_SECURITY_ID"])
                    pos["expiry"] = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat()
                pos["pnl_source"] = "Live LTP" if pos.get("security_id") else "Stored option candle"
        except Exception as e:
            logger.warning("%s option premium unavailable, keeping previous price: %s", mode.capitalize(), e)
            curr_premium = round(pos.get("current_price", pos["entry_price"]), 2)
        unrealized = round((curr_premium - pos["entry_price"]) * pos["qty"], 2)
        if pos.get("pnl_source") == "Dhan positions":
            unrealized = round(safe_float(pos.get("unrealized"), unrealized) or unrealized, 2)
        pct_chg = (curr_premium - pos["entry_price"]) / pos["entry_price"] * 100

        sl_pct  = config.get("sl_pct", 10)
        tp_pct  = config.get("tp_pct", 30)
        tsl_pct = config.get("trailing_sl_pct", 5)
        is_scalp_position = pos.get("strategy_mode") == "scalp_5s"
        scalp_breakeven_pct = safe_float(config.get("scalp_breakeven_pct"), 3.0) or 3.0
        if is_scalp_position:
            sl_pct = safe_float(config.get("scalp_stop_loss_pct"), 2.0) or 2.0
            tp_pct = safe_float(config.get("scalp_take_profit_pct"), 7.0) or 7.0
            tsl_pct = safe_float(config.get("scalp_trailing_sl_pct"), 1.0) or 1.0

        peak_price = max(
            safe_float(pos.get("peak_price")) or pos["entry_price"],
            curr_premium,
        )
        bot_state["open_position"]["peak_price"] = round(peak_price, 2)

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
        if is_scalp_position and not broker_managed_live_exit:
            scalp_breakeven_price = pos["entry_price"] * (1 + scalp_breakeven_pct / 100)
            if peak_price >= scalp_breakeven_price:
                bot_state["open_position"]["breakeven_armed"] = True
                bot_state["open_position"]["breakeven_price"] = round(pos["entry_price"], 2)
            if bot_state["open_position"].get("breakeven_armed") and curr_premium <= pos["entry_price"]:
                exit_reason = f"Scalp breakeven exit after +{scalp_breakeven_pct}% move"
        if not exit_reason and not broker_managed_live_exit and pct_chg <= -sl_pct:
            exit_reason = f"Stop loss hit ({sl_pct}%)"
        elif not exit_reason and not broker_managed_live_exit and pct_chg >= tp_pct:
            exit_reason = f"Target hit ({tp_pct}%)"
        elif not exit_reason and not broker_managed_live_exit and tsl_pct > 0 and peak_price > pos["entry_price"]:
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
                          "strategy_mode": pos.get("strategy_mode") or config.get("strategy_mode"),
                      })
            bot_state["open_position"] = None
            logger.info(f"[BOT] EXIT {pos['option_type']} {pos['strike']} pnl=₹{pnl} reason={exit_reason}")
        else:
            bot_state["open_position"]["current_price"] = curr_premium
            bot_state["open_position"]["unrealized"]    = unrealized

    # ── Check for new entry ──
    elif not blocked and signals.get("selected") in ("bullish", "bearish"):
        selected_source = signals.get("selected_source")
        signal_detail = signals.get(selected_source, {}) if selected_source in ("ema_5_39", "scalp_5s") else {}
        signal_key = "|".join(str(part or "") for part in (
            selected_source,
            signals.get("selected"),
            signal_detail.get("entry_type"),
            signal_detail.get("signal_timestamp") or market_timestamp,
        ))
        if signal_key and bot_state.get("last_entry_signal_key") == signal_key:
            bot_state["blocked_reason"] = "Already traded this signal candle"
            return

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
            sl_pct=config.get("sl_pct"),
            cfg=config,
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
        if mode == "live":
            try:
                tag = f"niftybot-entry-{int(time.time())}"
                entry_order_response, entry_order_id, super_order_prices = place_live_super_order(
                    security_id,
                    qty,
                    premium,
                    tag,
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
            "per_lot_cost": per_lot_cost,
            "strategy_mode": signals.get("selected_source"),
            "entry_signal": signal_detail,
            "unrealized": 0.0,
            "entry_time": datetime.datetime.now().isoformat(),
            "entry_order_id": entry_order_id,
            "entry_order_status": entry_order_status,
            "entry_order_response": entry_order_response,
            "super_order_id": entry_order_id,
            "super_order_prices": super_order_prices,
        }
        add_trade("ENTRY", option_type, strike, premium, None, qty, 0,
                  f"Signal: {signals['selected']} ({signals.get('selected_source', 'classic')})", {
                      "security_id": security_id,
                      "entry_order_id": entry_order_id,
                      "super_order_id": entry_order_id,
                      "super_order_prices": super_order_prices,
                      "entry_order_response": entry_order_response,
                      "lots": affordable_lots,
                      "lot_size": lot_size,
                      "sizing_capital": available_capital,
                      "sizing_capital_source": capital_source,
                      "per_lot_cost": per_lot_cost,
                      "strategy_mode": signals.get("selected_source"),
                      "entry_signal": signal_detail,
                  })
        bot_state["last_entry_signal_key"] = signal_key
        logger.info(f"[BOT] ENTRY {option_type} {strike} @ ₹{premium}")

    bot_state["status"] = "running"

def bot_loop():
    interval = config.get("candle_interval", 5)
    while bot_state["running"]:
        try:
            bot_tick()
        except Exception as e:
            logger.error(f"Bot tick error: {e}")
        if (
            bot_state.get("mode") == "live" or
            bot_state.get("open_position") or
            str(config.get("strategy_mode", "")).lower() in ("scalp_5s", "scalp", "5s_scalp")
        ):
            time.sleep(LIVE_PRICE_REFRESH_SECONDS)
        else:
            time.sleep(seconds_until_next_interval_bar(interval))

def load_spot_archive(start_date, end_date, interval=None):
    path = selected_spot_path(interval)
    if not os.path.exists(path):
        return pd.DataFrame()
    frame = pd.read_csv(path)
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    frame = frame.dropna(subset=["timestamp"]).sort_values("timestamp")
    mask = (
        (frame["timestamp"].dt.date >= start_date) &
        (frame["timestamp"].dt.date <= end_date)
    )
    return frame.loc[mask].reset_index(drop=True)

def load_option_archive(contract, interval=None):
    path = contract_archive_path(contract, interval=normalize_candle_interval(interval))
    if not os.path.exists(path):
        return pd.DataFrame()
    frame = pd.read_csv(path)
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    frame = frame.dropna(subset=["timestamp"]).sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last")
    return frame.reset_index(drop=True)

def get_option_row(option_cache, contract, timestamp, interval=None):
    security_id = str(contract["SEM_SMST_SECURITY_ID"])
    interval = normalize_candle_interval(interval)
    cache_key = f"{security_id}:{interval}"
    if cache_key not in option_cache:
        frame = load_option_archive(contract, interval=interval)
        option_cache[cache_key] = frame.set_index("timestamp") if not frame.empty else pd.DataFrame()
    frame = option_cache[cache_key]
    if frame.empty or timestamp not in frame.index:
        return None
    row = frame.loc[timestamp]
    if isinstance(row, pd.DataFrame):
        row = row.iloc[-1]
    return row

def build_enriched_atm_rows(frame, interval=None):
    interval = normalize_candle_interval(interval)
    option_cache = {}
    contract_cache = {}
    enriched_rows = []

    def add_option_snapshot(enriched, trade_date, timestamp, strike, option_type, prefix):
        cache_key = (trade_date.isoformat(), strike, option_type)
        if cache_key not in contract_cache:
            contract_cache[cache_key] = lookup_nifty_option_contract(trade_date, strike, option_type)
        contract = contract_cache[cache_key]
        if contract is None:
            return

        enriched[f"{prefix}_symbol"] = contract.get("SEM_TRADING_SYMBOL")
        enriched[f"{prefix}_security_id"] = str(contract.get("SEM_SMST_SECURITY_ID"))
        enriched[f"{prefix}_strike"] = strike
        enriched[f"{prefix}_expiry"] = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat()

        option_row = get_option_row(option_cache, contract, timestamp, interval=interval)
        if option_row is None:
            return

        for col in ["open", "high", "low", "close", "volume"]:
            value = safe_float(option_row.get(col))
            if value is not None:
                enriched[f"{prefix}_{col}"] = value

    for _, row in frame.iterrows():
        timestamp = row["timestamp"]
        trade_date = timestamp.date()
        strike = safe_float(row.get("atm_strike"))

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
        "strike_type",
        "candle_interval",
        "scalp_continuous_mode",
        "scalp_lookback_ticks",
        "scalp_confirm_ticks",
        "scalp_min_trend_points",
        "scalp_momentum_points",
        "scalp_breakeven_pct",
        "scalp_stop_loss_pct",
        "scalp_take_profit_pct",
        "scalp_trailing_sl_pct",
        "pullback_lookback_bars",
        "pullback_ema_buffer_pct",
        "signal_logic",
        "use_breakout",
        "use_rsi",
        "use_ma",
        "candle_interval",
    ):
        if key in params and params.get(key) not in (None, ""):
            bt_cfg[key] = params.get(key)

    capital = params.get("capital", 100000)
    brokerage = params.get("brokerage", 20)
    from_date = parse_iso_date(params.get("from_date"), datetime.date.today())
    to_date = parse_iso_date(params.get("to_date"), datetime.date.today())
    sl_pct = params.get("sl_pct", bt_cfg.get("sl_pct", 20)) / 100
    tp_pct = params.get("tp_pct", bt_cfg.get("tp_pct", 40)) / 100
    trailing_sl_pct = params.get("trailing_sl_pct", bt_cfg.get("trailing_sl_pct", 5)) / 100
    max_daily_loss_pct = params.get("max_daily_loss_pct", bt_cfg.get("max_daily_loss_pct", 10))
    lot_size = bt_cfg.get("lot_size", 65)
    entry_start_h, entry_start_m = map(int, str(bt_cfg.get("entry_start", "09:35")).split(":"))
    entry_end_h, entry_end_m = map(int, str(bt_cfg.get("entry_end", "14:30")).split(":"))
    entry_start_time = datetime.time(entry_start_h, entry_start_m)
    entry_end_time = datetime.time(entry_end_h, entry_end_m)
    force_exit = bt_cfg.get("force_exit", "15:15")
    force_h, force_m = map(int, force_exit.split(":"))
    force_exit_time = datetime.time(force_h, force_m)

    warmup_days = max(10, int(bt_cfg.get("backtest_warmup_days", 10) or 10))
    candle_interval = normalize_candle_interval(bt_cfg.get("candle_interval"))
    spot_df = load_spot_archive(from_date - datetime.timedelta(days=warmup_days), to_date, interval=candle_interval)
    if spot_df.empty:
        return {
            "error": f"No stored Dhan {candle_interval}-minute spot data available for the selected range. Keep the collector running after enabling Dhan Data APIs."
        }

    option_cache = {}
    close_history = []
    equity = capital
    equity_curve = [capital]
    trades_list = []
    wins = 0
    position = None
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
            opt_row = get_option_row(option_cache, position["contract"], bar_ts, interval=candle_interval)
            if opt_row is not None:
                curr_option_price = round(safe_float(opt_row["close"], position["entry_price"]) or position["entry_price"], 2)
                peak_price = max(position.get("peak_price", position["entry_price"]), curr_option_price)
                stop_price = position["entry_price"] * (1 - sl_pct)
                target_price = position["entry_price"] * (1 + tp_pct)
                trailing_stop_price = peak_price * (1 - trailing_sl_pct) if trailing_sl_pct > 0 and peak_price > position["entry_price"] else None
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
                    })
                    position = None
                else:
                    position["peak_price"] = peak_price

        if position is not None or len(close_history) < warmup:
            continue

        signal_candles = spot_df.iloc[:idx + 1].tail(200).copy()
        signals = compute_signals(close_history, bt_cfg, candles=signal_candles)
        combined = signals.get("selected", signals.get("combined"))
        if combined not in ("bullish", "bearish"):
            continue

        trade_date = next_ts.date()
        if trade_date < from_date or trade_date > to_date:
            continue
        if next_ts.time() < entry_start_time or next_ts.time() >= entry_end_time:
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

        opt_row = get_option_row(option_cache, contract, next_ts, interval=candle_interval)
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
            sl_pct=bt_cfg.get("sl_pct"),
            cfg=bt_cfg,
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
        "candle_interval": candle_interval,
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
            "candle_interval": candle_interval,
            "pullback_lookback_bars": bt_cfg.get("pullback_lookback_bars"),
            "pullback_ema_buffer_pct": bt_cfg.get("pullback_ema_buffer_pct"),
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
    reset_daily_metrics_if_due()
    refresh_live_open_position_prices()
    return jsonify(bot_state)

@app.route("/api/dhan/status")
def api_dhan_status():
    return jsonify({
        "collector": collector_state,
        "token": get_dhan_status(),
    })

@app.route("/api/data/atm")
def api_atm_data():
    limit = min(int(request.args.get("limit", 100)), 200)
    page = max(1, int(request.args.get("page", 1)))
    page_size = min(max(1, int(request.args.get("page_size", 20))), 100)
    interval = normalize_candle_interval(request.args.get("interval") or config.get("candle_interval"))
    path = selected_atm_path(interval)
    if not os.path.exists(path):
        return jsonify({"ok": False, "rows": [], "msg": f"No stored ATM {interval}-minute data found yet."})

    df = pd.read_csv(path)
    if df.empty:
        return jsonify({"ok": False, "rows": [], "msg": f"ATM {interval}-minute data file is empty."})

    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
        df = df.dropna(subset=["timestamp"]).sort_values("timestamp")

    total_rows = len(df)
    total_pages = max(1, (total_rows + page_size - 1) // page_size)
    page = min(page, total_pages)
    page_end = max(total_rows - ((page - 1) * page_size), 0)
    page_start = max(page_end - page_size, 0)

    rows = build_enriched_atm_rows(df.tail(limit), interval=interval)
    page_rows = build_enriched_atm_rows(df.iloc[page_start:page_end], interval=interval)
    latest = rows[-1] if rows else None
    return jsonify({
        "ok": True,
        "rows": rows,
        "page_rows": page_rows,
        "count": total_rows,
        "file": path,
        "interval": interval,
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
    strategy = request.args.get("strategy") or config.get("strategy_mode")
    selected_log = get_strategy_trade_log(strategy)
    return jsonify(selected_log[:limit])

@app.route("/api/journal")
def api_journal():
    month_value = request.args.get("month") or datetime.date.today().strftime("%Y-%m")
    try:
        month_start = datetime.datetime.strptime(month_value, "%Y-%m").date().replace(day=1)
    except Exception:
        month_start = datetime.date.today().replace(day=1)
    if month_start.month == 12:
        next_month = month_start.replace(year=month_start.year + 1, month=1)
    else:
        next_month = month_start.replace(month=month_start.month + 1)

    sync_daily_journal_csv()
    csv_rows = load_daily_journal_csv()
    daily = {}
    for row in csv_rows:
        row_date = parse_iso_date(str(row.get("date", ""))[:10], fallback=None)
        if row_date is None or row_date < month_start or row_date >= next_month:
            continue
        day_key = row_date.isoformat()
        pnl = round(safe_float(row.get("pnl"), 0.0) or 0.0, 2)
        daily[day_key] = {
            "date": day_key,
            "pnl": pnl,
            "entries": int(safe_float(row.get("entries"), 0) or 0),
            "exits": int(safe_float(row.get("closed_trades"), 0) or 0),
            "closed_trades": int(safe_float(row.get("closed_trades"), 0) or 0),
            "wins": int(safe_float(row.get("wins"), 0) or 0),
            "losses": int(safe_float(row.get("losses"), 0) or 0),
            "normal": int(safe_float(row.get("normal_trades"), 0) or 0),
            "scalp_5s": int(safe_float(row.get("scalp_5s_trades"), 0) or 0),
            "total_trades": int(safe_float(row.get("total_trades"), 0) or 0),
            "status": str(row.get("status") or ("profit" if pnl > 0 else "loss" if pnl < 0 else "flat")),
        }

    all_trades = []
    for source, log in (("normal", trade_log), ("scalp_5s", scalp_trade_log)):
        for trade in log:
            if not isinstance(trade, dict):
                continue
            trade_date = parse_iso_date(str(trade.get("timestamp", ""))[:10], fallback=None)
            if trade_date is None or trade_date < month_start or trade_date >= next_month:
                continue
            enriched = dict(trade)
            enriched["journal_source"] = source
            all_trades.append(enriched)

    days = []
    cur = month_start
    while cur < next_month:
        item = daily.get(cur.isoformat(), {
            "date": cur.isoformat(),
            "pnl": 0.0,
            "entries": 0,
            "exits": 0,
            "closed_trades": 0,
            "wins": 0,
            "losses": 0,
            "normal": 0,
            "scalp_5s": 0,
            "total_trades": 0,
            "status": "flat",
        })
        item["day"] = cur.day
        days.append(item)
        cur += datetime.timedelta(days=1)

    total_pnl = round(sum(day["pnl"] for day in days), 2)
    total_exits = sum(day["exits"] for day in days)
    wins = sum(day["wins"] for day in days)
    return jsonify({
        "ok": True,
        "month": month_start.strftime("%Y-%m"),
        "month_label": month_start.strftime("%B, %Y"),
        "start_weekday": month_start.weekday(),
        "days": days,
        "summary": {
            "pnl": total_pnl,
            "entries": sum(day["entries"] for day in days),
            "exits": total_exits,
            "wins": wins,
            "losses": sum(day["losses"] for day in days),
            "win_rate": round(wins / total_exits * 100, 1) if total_exits else 0.0,
            "csv_file": JOURNAL_DAILY_CSV_FILE,
        },
        "recent_trades": sorted(
            all_trades,
            key=lambda t: str(t.get("timestamp", "")),
            reverse=True,
        )[:20],
    })

@app.route("/api/config", methods=["GET"])
def api_config_get():
    return jsonify(config)

@app.route("/api/config", methods=["POST"])
def api_config_post():
    global dhan
    data = request.get_json()
    credentials_changed = any(k in data for k in ("dhan_client_id", "dhan_access_token"))
    config.update(data)
    if "candle_interval" in data:
        config["candle_interval"] = normalize_candle_interval(config.get("candle_interval"))
    save_config()
    if "strategy_mode" in data and not bot_state.get("running"):
        restore_bot_metrics_from_trades()
        restore_open_position_from_trades()
    if credentials_changed:
        dhan = None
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
            return jsonify({
                "ok": True,
                "msg": "Connected to Dhan",
                "data": limits.get("data", limits),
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
                      "strategy_mode": pos.get("strategy_mode") or config.get("strategy_mode"),
                  })
        bot_state["open_position"] = None
    bot_state["running"] = False
    bot_state["status"]  = "idle"
    logger.info("Bot stopped")
    return jsonify({"ok": True})

@app.route("/api/bot/reset", methods=["POST"])
def api_bot_reset():
    reset_bot_state(clear_trades=False)
    return jsonify({"ok": True})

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
        "scalp_continuous_mode",
        "scalp_lookback_ticks",
        "scalp_confirm_ticks",
        "scalp_min_trend_points",
        "scalp_momentum_points",
        "scalp_breakeven_pct",
        "scalp_stop_loss_pct",
        "scalp_take_profit_pct",
        "scalp_trailing_sl_pct",
        "signal_logic",
        "use_breakout",
        "use_rsi",
        "use_ma",
    ):
        if key not in params or params.get(key) in (None, ""):
            params[key] = config.get(key)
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
    prefetch_nifty_history()
    prefetch_intraday_spot_history()
    start_dhan_token_renewer()
    start_daily_reset_scheduler()
    start_dhan_data_collector()
    auto_start_bot_at_configured_time()
    print("\n" + "="*55)
    print("  Nifty Options Algo Bot — Server starting")
    print("  Dashboard: http://localhost:5000")
    print("="*55 + "\n")
    app.run(debug=True, host="0.0.0.0", port=5000, use_reloader=False)

