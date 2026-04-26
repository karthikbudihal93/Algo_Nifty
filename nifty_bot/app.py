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
        "combined": "neutral"
    },
    "last_update": None,
    "last_live_price_update": None,
    "blocked_reason": None
}

trade_log   = []    # paper/live trades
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
HISTORICAL_DATA_FILE = os.path.join(DATA_DIR, "nifty_50_daily.csv")
DHAN_DATA_DIR = os.path.join(DATA_DIR, "dhan")
DHAN_SECURITY_MASTER_FILE = os.path.join(DHAN_DATA_DIR, "security_id_list.csv")
DHAN_SPOT_5M_FILE = os.path.join(DHAN_DATA_DIR, "nifty_spot_5m.csv")
ATM_SPOT_5M_FILE = os.path.join(DHAN_DATA_DIR, "nifty_atm_5m.csv")
DHAN_OPTIONS_DIR = os.path.join(DHAN_DATA_DIR, "options")
DATA_SPOT_5M_FILE = os.path.join(DATA_DIR, "nifty_spot_5m.csv")
DATA_ATM_5M_FILE = os.path.join(DATA_DIR, "nifty_atm_5m.csv")
DHAN_RENEW_URL = "https://api.dhan.co/v2/RenewToken"
TOKEN_RENEWAL_BUFFER_SECONDS = 120

DEFAULT_CONFIG = {
    "underlying": "NIFTY 50",
    "expiry": "weekly",
    "strike_type": "ATM",
    "lots": 1,
    "lot_size": 75,
    "option_type": "AUTO",
    "sl_pct": 10,
    "tp_pct": 50,
    "trailing_sl_pct": 0,
    "max_daily_loss": 1000,
    "rsi_period": 14,
    "rsi_overbought": 65,
    "rsi_oversold": 35,
    "ma_fast": 5,
    "ma_slow": 20,
    "breakout_bars": 30,
    "signal_logic": "AND",
    "entry_start": "09:20",
    "entry_end": "14:30",
    "force_exit": "15:15",
    "candle_interval": 5,
    "use_breakout": True,
    "use_rsi": False,
    "use_ma": True,
    "dhan_client_id": "",
    "dhan_access_token": "",
    "dhan_token_refresh_interval_seconds": 43200,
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

def load_trades():
    global trade_log
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE) as f:
            trade_log = json.load(f)
    else:
        trade_log = []

def restore_bot_metrics_from_trades():
    initial_capital = config.get("initial_capital", 10000)
    today = datetime.date.today()

    realized_trades = [t for t in trade_log if str(t.get("type")) == "EXIT"]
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

def start_dhan_token_renewer():
    thread = threading.Thread(target=dhan_token_renewer_loop, daemon=True)
    thread.start()

def save_trades():
    os.makedirs("logs", exist_ok=True)
    with open(LOG_FILE, "w") as f:
        json.dump(trade_log[-500:], f, indent=2)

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

def safe_float(value, default=None):
    try:
        if pd.isna(value):
            return default
        return float(value)
    except Exception:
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
    response = dhan_client.intraday_minute_data(
        str(security_id),
        exchange_segment,
        instrument_type,
        from_date.isoformat(),
        to_date.isoformat(),
        interval=interval,
    )
    return normalize_dhan_candles(response)

def contract_archive_path(contract):
    expiry = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).strftime("%Y%m%d")
    symbol = sanitize_filename(contract["SEM_TRADING_SYMBOL"])
    return os.path.join(DHAN_OPTIONS_DIR, f"{contract['SEM_SMST_SECURITY_ID']}_{symbol}_{expiry}_5m.csv")

def fetch_and_store_contract_history(contract, from_date, to_date):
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
    return path, frame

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

def seconds_until_next_five_minute_bar():
    now = datetime.datetime.now()
    next_minute = ((now.minute // 5) + 1) * 5
    next_run = now.replace(second=5, microsecond=0)
    if next_minute >= 60:
        next_run = (next_run + datetime.timedelta(hours=1)).replace(minute=0)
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
        time.sleep(seconds_until_next_five_minute_bar())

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

    entry_start = config.get("entry_start", "09:20")
    sh, sm = map(int, entry_start.split(":"))
    start_t = datetime.time(sh, sm)
    if t < start_t:
        return f"Before entry window ({entry_start})"

    if t < datetime.time(9, 15):
        return "Market not open yet (9:15 AM)"

    return None

# ─────────────────────────────────────────
# Indicator simulation (replace with real Dhan data)
# ─────────────────────────────────────────
price_history = [24150.0]
LIVE_PRICE_REFRESH_SECONDS = 10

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

    return {
        "rsi":      {"value": rsi_val, "signal": rsi_sig},
        "ma":       {"fast": ema_fast, "slow": ema_slow, "signal": ma_sig},
        "breakout": {"high": round(bo_high,2), "low": round(bo_low,2), "signal": bo_sig},
        "combined": combined
    }

# ─────────────────────────────────────────
# Paper trading engine
# ─────────────────────────────────────────
def add_trade(trade_type, option_type, strike, entry_price, exit_price, qty, pnl, reason):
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
    trade_log.insert(0, entry)
    save_trades()
    return entry

def get_atm_strike(price):
    return round(price / 50) * 50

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

def get_paper_option_contract_and_price(trade_date, strike, option_type):
    contract = lookup_nifty_option_contract(trade_date, strike, option_type)
    if contract is None:
        raise RuntimeError(f"Could not map paper {option_type} contract for strike {strike}.")

    archived = load_option_archive(contract)
    if archived.empty:
        raise RuntimeError(f"No stored option candles found for paper {option_type} {strike}.")

    premium = round(float(archived.iloc[-1]["close"]), 2)
    return contract, premium

def get_position_market_price(position, mode="paper"):
    trade_date = datetime.date.today()
    strike = position["strike"]
    option_type = position["option_type"]

    contract = None
    if mode == "live" and position.get("security_id"):
        try:
            premium = round(get_live_dhan_ltp("NSE_FNO", position["security_id"]), 2)
            return contract, premium
        except Exception as e:
            logger.warning("Live Dhan LTP failed for open %s %s %s: %s", strike, option_type, position.get("security_id"), e)

    contract = lookup_nifty_option_contract(trade_date, strike, option_type)
    if contract is None:
        raise RuntimeError(f"Could not map contract for open {option_type} {strike}.")

    archived = load_option_archive(contract)
    if archived.empty:
        raise RuntimeError(f"No stored option candles found for open {option_type} {strike}.")

    premium = round(float(archived.iloc[-1]["close"]), 2)
    return contract, premium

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
        "portfolio": config.get("initial_capital", 10000),
        "last_update": None,
        "last_live_price_update": None,
    })
    if clear_trades:
        trade_log = []
        save_trades()

def refresh_live_open_position_prices(force=False):
    if not bot_state.get("running"):
        return
    if bot_state.get("mode") != "live":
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
    except Exception as e:
        logger.warning("Live 10-second NIFTY refresh unavailable: %s", e)

    pos = bot_state.get("open_position")
    if pos:
        try:
            contract, curr_premium = get_position_market_price(pos, mode="live")
            if contract is not None:
                pos["security_id"] = str(contract["SEM_SMST_SECURITY_ID"])
                pos["expiry"] = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat()
            unrealized = round((curr_premium - pos["entry_price"]) * pos["qty"], 2)
            pos["current_price"] = curr_premium
            pos["unrealized"] = unrealized
            changed = True
        except Exception as e:
            logger.warning("Live 10-second option refresh unavailable, keeping latest paper price: %s", e)

    bot_state["last_live_price_update"] = now.isoformat()
    if changed:
        bot_state["last_update"] = now.isoformat()

def bot_tick():
    global bot_state
    if not bot_state["running"]:
        return
    mode = bot_state.get("mode", "paper")

    if mode == "live":
        try:
            price = get_live_nifty_price()
            stored_spot = get_stored_spot_history()
            real_prices = stored_spot["close"].tail(199).tolist() if stored_spot is not None else price_history[-199:]
            real_prices.append(price)
            price_history.clear()
            price_history.extend(real_prices)
        except Exception as e:
            logger.warning("Live Dhan NIFTY price unavailable, using stored/simulated price: %s", e)
            stored_spot = get_stored_spot_history()
            if stored_spot is not None:
                real_prices = stored_spot["close"].tail(200).tolist()
                price_history.clear()
                price_history.extend(real_prices)
                price = round(float(real_prices[-1]), 2)
            else:
                price = simulate_price_tick()
    else:
        stored_spot = get_stored_spot_history()
        if stored_spot is not None:
            real_prices = stored_spot["close"].tail(200).tolist()
            price_history.clear()
            price_history.extend(real_prices)
            price = round(float(real_prices[-1]), 2)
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
            contract, curr_premium = get_position_market_price(pos, mode=mode)
            if mode == "live" and contract is not None:
                pos["security_id"] = str(contract["SEM_SMST_SECURITY_ID"])
                pos["expiry"] = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat()
        except Exception as e:
            logger.warning("%s option premium unavailable, keeping previous price: %s", mode.capitalize(), e)
            curr_premium = round(pos.get("current_price", pos["entry_price"]), 2)
        unrealized = round((curr_premium - pos["entry_price"]) * pos["qty"], 2)
        pct_chg = (curr_premium - pos["entry_price"]) / pos["entry_price"] * 100

        sl_pct  = config.get("sl_pct", 10)
        tp_pct  = config.get("tp_pct", 30)
        tsl_pct = config.get("trailing_sl_pct", 5)

        peak_price = max(
            safe_float(pos.get("peak_price")) or pos["entry_price"],
            curr_premium,
        )
        bot_state["open_position"]["peak_price"] = round(peak_price, 2)

        exit_reason = None
        if pct_chg <= -sl_pct:
            exit_reason = f"Stop loss hit ({sl_pct}%)"
        elif pct_chg >= tp_pct:
            exit_reason = f"Target hit ({tp_pct}%)"
        elif peak_price > pos["entry_price"]:
            trailing_stop_price = peak_price * (1 - tsl_pct / 100)
            if curr_premium <= trailing_stop_price:
                exit_reason = f"Trailing stop hit ({tsl_pct}%)"
        elif blocked and "force" in str(blocked).lower():
            exit_reason = "Force exit — time"
        elif blocked and "Expiry" in str(blocked):
            exit_reason = "Expiry day 3 PM force exit"

        if exit_reason:
            pnl = round((curr_premium - pos["entry_price"]) * pos["qty"] - 40, 2)
            bot_state["today_pnl"]   = round(bot_state["today_pnl"]  + pnl, 2)
            bot_state["total_pnl"]   = round(bot_state["total_pnl"]  + pnl, 2)
            bot_state["portfolio"]   = round(bot_state["portfolio"]   + pnl, 2)
            bot_state["total_trades"] += 1
            bot_state["trades_today"] += 1
            if pnl > 0:
                bot_state["wins"] += 1
            add_trade("EXIT", pos["option_type"], pos["strike"],
                      pos["entry_price"], curr_premium, pos["qty"], pnl, exit_reason)
            bot_state["open_position"] = None
            logger.info(f"[BOT] EXIT {pos['option_type']} {pos['strike']} pnl=₹{pnl} reason={exit_reason}")
        else:
            bot_state["open_position"]["current_price"] = curr_premium
            bot_state["open_position"]["unrealized"]    = unrealized

    # ── Check for new entry ──
    elif not blocked and signals["combined"] in ("bullish", "bearish"):
        mdl = config.get("max_daily_loss", 5000)
        if bot_state["today_pnl"] <= -mdl:
            bot_state["blocked_reason"] = f"Max daily loss ₹{mdl:,} reached"
            return

        opt_cfg = config.get("option_type", "AUTO")
        if opt_cfg == "CE":
            option_type = "CE"
        elif opt_cfg == "PE":
            option_type = "PE"
        else:
            option_type = "CE" if signals["combined"] == "bullish" else "PE"

        strike = get_atm_strike(price)
        try:
            if mode == "live":
                contract, premium = get_live_option_contract_and_price(datetime.date.today(), strike, option_type)
                security_id = str(contract["SEM_SMST_SECURITY_ID"])
            else:
                contract, premium = get_paper_option_contract_and_price(datetime.date.today(), strike, option_type)
                security_id = None
            expiry = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat()
        except Exception as e:
            bot_state["blocked_reason"] = f"{mode.capitalize()} option premium unavailable: {e}"
            logger.warning(bot_state["blocked_reason"])
            return
        qty = config.get("lots", 1) * config.get("lot_size", 75)

        bot_state["open_position"] = {
            "option_type": option_type,
            "strike": strike,
            "security_id": security_id,
            "expiry": expiry,
            "entry_price": premium,
            "current_price": premium,
            "peak_price": premium,
            "qty": qty,
            "unrealized": 0.0,
            "entry_time": datetime.datetime.now().isoformat()
        }
        add_trade("ENTRY", option_type, strike, premium, None, qty, 0,
                  f"Signal: {signals['combined']}")
        logger.info(f"[BOT] ENTRY {option_type} {strike} @ ₹{premium}")

    bot_state["status"] = "running"

def bot_loop():
    interval = config.get("candle_interval", 5)
    while bot_state["running"]:
        try:
            bot_tick()
        except Exception as e:
            logger.error(f"Bot tick error: {e}")
        time.sleep(max(60, interval * 60))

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
    path = contract_archive_path(contract)
    if not os.path.exists(path):
        return pd.DataFrame()
    frame = pd.read_csv(path)
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], errors="coerce")
    frame = frame.dropna(subset=["timestamp"]).sort_values("timestamp").drop_duplicates(subset=["timestamp"], keep="last")
    return frame.reset_index(drop=True)

def get_option_row(option_cache, contract, timestamp):
    security_id = str(contract["SEM_SMST_SECURITY_ID"])
    if security_id not in option_cache:
        frame = load_option_archive(contract)
        option_cache[security_id] = frame.set_index("timestamp") if not frame.empty else pd.DataFrame()
    frame = option_cache[security_id]
    if frame.empty or timestamp not in frame.index:
        return None
    row = frame.loc[timestamp]
    if isinstance(row, pd.DataFrame):
        row = row.iloc[-1]
    return row

def build_enriched_atm_rows(frame):
    option_cache = {}
    contract_cache = {}
    enriched_rows = []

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
            cache_key = (trade_date.isoformat(), strike, option_type)
            if cache_key not in contract_cache:
                contract_cache[cache_key] = lookup_nifty_option_contract(trade_date, strike, option_type)
            contract = contract_cache[cache_key]
            if contract is None:
                continue

            enriched[f"{prefix}_symbol"] = contract.get("SEM_TRADING_SYMBOL")
            enriched[f"{prefix}_security_id"] = str(contract.get("SEM_SMST_SECURITY_ID"))
            enriched[f"{prefix}_expiry"] = pd.to_datetime(contract["SEM_EXPIRY_DATE"]).date().isoformat()

            option_row = get_option_row(option_cache, contract, timestamp)
            if option_row is None:
                continue

            for col in ["open", "high", "low", "close", "volume"]:
                value = safe_float(option_row.get(col))
                if value is not None:
                    enriched[f"{prefix}_{col}"] = value

        enriched_rows.append(enriched)

    return enriched_rows

def run_option_archive_backtest(params):
    bt_cfg = dict(config)
    for key in (
        "lot_size",
        "force_exit",
        "rsi_period",
        "rsi_overbought",
        "rsi_oversold",
        "ma_fast",
        "ma_slow",
        "breakout_bars",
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
    sl_pct = params.get("sl_pct", 20) / 100
    tp_pct = params.get("tp_pct", 40) / 100
    trailing_sl_pct = params.get("trailing_sl_pct", bt_cfg.get("trailing_sl_pct", 5)) / 100
    max_daily_loss = params.get("max_daily_loss", bt_cfg.get("max_daily_loss", 1000))
    lot_size = bt_cfg.get("lot_size", 75)
    force_exit = bt_cfg.get("force_exit", "15:15")
    force_h, force_m = map(int, force_exit.split(":"))
    force_exit_time = datetime.time(force_h, force_m)

    spot_df = load_spot_archive(from_date, to_date)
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
    daily_pnl = {}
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
                peak_price = position.get("peak_price", position["entry_price"])
                stop_price = position["entry_price"] * (1 - sl_pct)
                target_price = position["entry_price"] * (1 + tp_pct)
                trailing_stop_price = peak_price * (1 - trailing_sl_pct) if trailing_sl_pct > 0 and peak_price > position["entry_price"] else None
                exit_price = None
                exit_reason = None

                if safe_float(opt_row["low"]) <= stop_price:
                    exit_price = round(stop_price, 2)
                    exit_reason = "Stop loss hit"
                elif safe_float(opt_row["high"]) >= target_price:
                    exit_price = round(target_price, 2)
                    exit_reason = "Target hit"
                elif trailing_stop_price is not None and safe_float(opt_row["low"]) <= trailing_stop_price:
                    exit_price = round(trailing_stop_price, 2)
                    exit_reason = "Trailing stop hit"
                elif bar_ts.time() >= force_exit_time:
                    exit_price = round(safe_float(opt_row["close"]), 2)
                    exit_reason = "Force exit"
                elif idx == len(spot_df) - 2:
                    exit_price = round(safe_float(opt_row["close"]), 2)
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
                    position["peak_price"] = max(peak_price, safe_float(opt_row["high"], peak_price) or peak_price)

        if position is not None or len(close_history) < warmup:
            continue

        signals = compute_signals(close_history, bt_cfg)
        combined = signals["combined"]
        if combined not in ("bullish", "bearish"):
            continue

        trade_date = next_ts.date()
        if daily_pnl.get(trade_date, 0.0) <= -max_daily_loss:
            continue
        strike = get_atm_strike(float(next_bar["open"]))
        option_type = "CE" if combined == "bullish" else "PE"
        contract = lookup_nifty_option_contract(trade_date, strike, option_type)
        if contract is None:
            continue

        opt_row = get_option_row(option_cache, contract, next_ts)
        if opt_row is None:
            continue

        entry_price = safe_float(opt_row["open"])
        if entry_price is None or entry_price <= 0:
            continue

        per_lot_cost = entry_price * lot_size + brokerage * 2
        affordable_lots = int(equity // per_lot_cost) if per_lot_cost > 0 else 0
        if affordable_lots <= 0:
            continue

        qty = affordable_lots * lot_size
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
        "wins": wins,
        "losses": n - wins,
        "max_drawdown": round(max_dd, 2),
        "sharpe": sharpe,
        "avg_pnl": avg_pnl,
        "final_capital": round(equity, 2),
        "equity_curve": equity_curve,
        "pnl_series": pnl_series[-50:],
        "trades": trades_list[-30:],
        "data_source": DHAN_DATA_DIR,
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "config_used": {
            "sl_pct": params.get("sl_pct", bt_cfg.get("sl_pct")),
            "tp_pct": params.get("tp_pct", bt_cfg.get("tp_pct")),
            "trailing_sl_pct": params.get("trailing_sl_pct", bt_cfg.get("trailing_sl_pct")),
            "max_daily_loss": params.get("max_daily_loss", bt_cfg.get("max_daily_loss")),
            "rsi_period": bt_cfg.get("rsi_period"),
            "rsi_overbought": bt_cfg.get("rsi_overbought"),
            "rsi_oversold": bt_cfg.get("rsi_oversold"),
            "ma_fast": bt_cfg.get("ma_fast"),
            "ma_slow": bt_cfg.get("ma_slow"),
            "breakout_bars": bt_cfg.get("breakout_bars"),
            "signal_logic": bt_cfg.get("signal_logic"),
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
    path = DATA_ATM_5M_FILE if os.path.exists(DATA_ATM_5M_FILE) else ATM_SPOT_5M_FILE
    if not os.path.exists(path):
        return jsonify({"ok": False, "rows": [], "msg": "No stored ATM 5-minute data found yet."})

    df = pd.read_csv(path)
    if df.empty:
        return jsonify({"ok": False, "rows": [], "msg": "ATM 5-minute data file is empty."})

    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"], errors="coerce")
        df = df.dropna(subset=["timestamp"]).sort_values("timestamp")

    rows = build_enriched_atm_rows(df.tail(limit))
    latest = rows[-1] if rows else None
    return jsonify({
        "ok": True,
        "rows": rows,
        "count": len(rows),
        "file": path,
        "latest": latest,
    })

@app.route("/api/trades")
def api_trades():
    limit = int(request.args.get("limit", 50))
    return jsonify(trade_log[:limit])

@app.route("/api/config", methods=["GET"])
def api_config_get():
    return jsonify(config)

@app.route("/api/config", methods=["POST"])
def api_config_post():
    global dhan
    data = request.get_json()
    credentials_changed = any(k in data for k in ("dhan_client_id", "dhan_access_token"))
    config.update(data)
    save_config()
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
            return jsonify({"ok": True, "msg": "Connected to Dhan", "data": limits.get("data", limits)})
        return jsonify({"ok": False, "msg": "Connection failed", "data": limits})
    except Exception as e:
        return jsonify({"ok": False, "msg": str(e)})

@app.route("/api/bot/start", methods=["POST"])
def api_bot_start():
    if bot_state["running"]:
        return jsonify({"ok": False, "msg": "Bot already running"})
    data = request.get_json() or {}
    bot_state["mode"]    = data.get("mode", "paper")
    bot_state["running"] = True
    bot_state["status"]  = "starting"
    t = threading.Thread(target=bot_loop, daemon=True)
    t.start()
    logger.info(f"Bot started in {bot_state['mode']} mode")
    return jsonify({"ok": True})

@app.route("/api/bot/stop", methods=["POST"])
def api_bot_stop():
    bot_state["running"] = False
    bot_state["status"]  = "idle"
    # Force-close any open position
    if bot_state["open_position"]:
        pos = bot_state["open_position"]
        pnl = pos.get("unrealized", 0)
        bot_state["today_pnl"]   = round(bot_state["today_pnl"] + pnl, 2)
        bot_state["total_pnl"]   = round(bot_state["total_pnl"] + pnl, 2)
        add_trade("EXIT", pos["option_type"], pos["strike"],
                  pos["entry_price"], pos.get("current_price", pos["entry_price"]),
                  pos["qty"], pnl, "Bot stopped by user")
        bot_state["open_position"] = None
    logger.info("Bot stopped")
    return jsonify({"ok": True})

@app.route("/api/bot/reset", methods=["POST"])
def api_bot_reset():
    reset_bot_state(clear_trades=True)
    return jsonify({"ok": True})

@app.route("/api/backtest", methods=["POST"])
def api_backtest():
    global bt_results
    params = request.get_json() or {}
    for key in (
        "sl_pct",
        "tp_pct",
        "trailing_sl_pct",
        "max_daily_loss",
        "lots",
        "rsi_period",
        "rsi_overbought",
        "rsi_oversold",
        "ma_fast",
        "ma_slow",
        "breakout_bars",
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
    prefetch_nifty_history()
    prefetch_intraday_spot_history()
    start_dhan_token_renewer()
    start_dhan_data_collector()
    print("\n" + "="*55)
    print("  Nifty Options Algo Bot — Server starting")
    print("  Dashboard: http://localhost:5000")
    print("="*55 + "\n")
    app.run(debug=True, host="0.0.0.0", port=5000, use_reloader=False)
