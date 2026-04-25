# 📚 Nifty Options Trading Bot - Complete Guide

> **What is this?** This is an automated trading bot that buys and sells NIFTY options (a type of stock market derivative) based on computer-generated signals. Think of it as a robot that watches the market and makes trades for you!

---

## 🧐 What Does This Bot Actually Do?

Imagine you have a friend who watches the stock market all day and tells you:
- "Hey, the market looks bullish today - maybe buy a CALL option!"
- "Uh oh, the market looks bearish - maybe buy a PUT option!"

This bot is exactly that friend! It:

1. **Watches NIFTY 50** (India's main stock index) every 5 minutes
2. **Analyzes price patterns** using 3 different indicators (RSI, EMA, Breakout)
3. **Makes decisions** - if 2 out of 3 indicators agree, it takes action
4. **Trades automatically** - either in "paper mode" (simulation) or "live mode" (real money via Dhan broker)

---

## 🏗️ How the Bot is Built (Architecture)

Let me explain each part like you're in school! 🏫

### 📁 Project Folder Structure

```
nifty_options_bot/
├── nifty_bot/                    # Main trading application
│   ├── app.py                    # The brain - Flask web server
│   ├── download_historical_data.py # Downloads old market data
│   ├── requirements.txt          # List of Python packages needed
│   ├── data/                     # Live trading data
│   ├── logs/                      # Trade records
│   └── templates/                # Web dashboard (HTML)
│
├── automation/                   # Helper scripts for Dhan API
│   ├── generate_dhan_token.py    # Creates new login token
│   ├── renew_dhan_token.py       # Renews expired token
│   └── *.ps1                     # Windows automation scripts
│
└── data/                         # Market data storage
    ├── config.json               # Your trading settings
    ├── nifty_50_daily.csv        # Daily NIFTY prices (2 years)
    ├── nifty_spot_5m.csv         # 5-minute NIFTY prices
    └── dhan/                     # Data from Dhan broker
        ├── nifty_spot_5m.csv
        └── options/              # Individual option price files
```

---

## 🔄 How Data Flows Through the System

```
┌─────────────────────────────────────────────────────────────────┐
│                    STEP 1: DATA COLLECTION                      │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│   Dhan API (Broker) ──────► Live prices                        │
│        │                                                       │
│        ▼                                                       │
│   Yahoo Finance ──────────► Backup prices                      │
│        │                                                       │
│        ▼                                                       │
│   CSV Files ───────────────► Historical data                   │
│                                                                 │
└────────────────────────────┬────────────────────────────────────┘
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                 STEP 2: SIGNAL GENERATION                       │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│   Raw Prices ──► RSI Indicator ──► Oversold/Overbought?        │
│              ──► EMA Indicator ──► Trend direction?            │
│              ──► Breakout Indicator ──► New highs/lows?       │
│                                                                 │
│   Combine all 3 ──► Final Decision: BULLISH / BEARISH / NEUTRAL│
│                                                                 │
└────────────────────────────┬────────────────────────────────────┘
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                    STEP 3: TRADE EXECUTION                      │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│   IF signal is BULLISH  ──► Buy CE (Call) option               │
│   IF signal is BEARISH  ──► Buy PE (Put) option                │
│   IF signal is NEUTRAL  ──► Do nothing (wait)                 │
│                                                                 │
│   Check conditions:                                             │
│   ✓ Market is open (9:20 AM - 2:30 PM)                         │
│   ✓ No existing position open                                  │
│   ✓ Not lost too much today                                    │
│   ✓ Not Tuesday after 3 PM (expiry day rule)                  │
│                                                                 │
└────────────────────────────┬────────────────────────────────────┘
                             ▼
┌─────────────────────────────────────────────────────────────────┐
│                  STEP 4: POSITION MANAGEMENT                    │
├─────────────────────────────────────────────────────────────────┤
│                                                                 │
│   Monitor open trade every 5 minutes:                          │
│                                                                 │
│   ✗ Stop Loss hit    ──► Exit trade (default: -10%)           │
│   ✓ Take Profit hit  ──► Exit trade (default: +50%)            │
│   ✓ 3:15 PM reached  ──► Force close all positions             │
│                                                                 │
│   Log every trade to trades.json for record keeping            │
│                                                                 │
└─────────────────────────────────────────────────────────────────┘
```

---

## 📊 The Three Indicators Explained (Like You're 10!)

### 1. RSI (Relative Strength Index) - The "Thermometer" 🌡️

> **Simple analogy:** Think of RSI like a thermometer for the market!
> - **Below 35** = Cold/oversold = Market might go UP 📈
> - **Above 65** = Hot/overbought = Market might go DOWN 📉

### 2. EMA (Exponential Moving Average) - The "Trend Tracker" 📈

> **Simple analogy:** Imagine you're tracking a runner!
> - **Fast EMA (5 periods)** = Where the runner is NOW
> - **Slow EMA (20 periods)** = Where the runner was recently
> - If NOW is ahead of RECENT = Uptrend (BUY!)
> - If NOW is behind RECENT = Downtrend (SELL!)

### 3. Breakout - The "High/Low Detector" 🎯

> **Simple analogy:** Like watching a rubber band!
> - Price breaks ABOVE 30-day high = Bullish breakout 📈
> - Price breaks BELOW 30-day low = Bearish breakout 📉

### How They Combine

| Signal 1 | Signal 2 | Signal 3 | Final Decision |
|----------|----------|----------|----------------|
| Bullish  | Bullish  | Neutral  | **BUY CE** (2 bullish) |
| Bearish  | Bearish  | Neutral  | **BUY PE** (2 bearish) |
| Bullish  | Bearish  | Neutral  | NEUTRAL (conflicting) |
| Bullish  | Bullish  | Bullish  | **STRONG BUY CE** |

---

## 🖥️ The Web Dashboard

When you run the bot, you get a beautiful dashboard at **http://localhost:5000**

### What you can see:
- 📊 Current NIFTY price and signals
- 💼 Your portfolio value and P&L
- 📈 Open position details
- 📜 Trade history
- ⚙️ Configuration settings

---

## 🚀 How to Setup on a NEW Computer

### Step 1: Install Python
1. Download Python from [python.org](https://www.python.org/downloads/)
2. **IMPORTANT:** During installation, check ✅ "Add Python to PATH"
3. Verify: Open terminal and type `python --version`

### Step 2: Clone or Download the Project
```bash
# If using Git:
git clone https://github.com/your-repo/nifty_options_bot.git
cd nifty_options_bot

# Or simply download the ZIP and extract
```

### Step 3: Create a Virtual Environment
```bash
# Create a virtual environment (keeps packages isolated)
python -m venv .venv

# Activate it (Windows):
.venv\Scripts\activate.ps1

# Activate it (Mac/Linux):
source .venv/bin/activate
```

### Step 4: Install Required Packages
```bash
# Install all dependencies at once
pip install -r nifty_bot/requirements.txt

# If requirements.txt doesn't exist, install manually:
pip install flask flask-cors dhanhq pandas ta requests yfinance
```

### Step 5: Configure Dhan API (For Live Trading)

> **Note:** If you only want to test in Paper Trading mode, you can skip this step!

1. Go to [Dhan HQ](https://dhanhq.co) and login
2. Go to **My Account → API Section**
3. Generate your **Client ID** and **Access Token**
4. **Important:** Add your IP to the whitelist:
   - Check your IP at [whatismyip.com](https://whatismyip.com)
   - Add it in Dhan's IP Whitelist settings
5. Edit `data/config.json` and add your credentials:
```json
{
    "dhan_client_id": "Your_Client_ID",
    "dhan_access_token": "Your_Access_Token"
}
```

> ⚠️ **Token Expiry Note:** Dhan access tokens expire every 24 hours! You'll need to renew them daily. The bot will alert you when the token expires.

### Step 6: Run the Server
```bash
# Make sure you're in the project folder
cd nifty_options_bot

# Activate virtual environment (if not already activated)
.venv\Scripts\activate.ps1    # Windows
# OR
source .venv/bin/activate    # Mac/Linux

# Start the bot
python nifty_bot/app.py
```

### Step 7: Open the Dashboard
```
Open your browser and go to:
http://localhost:5000
```

---

## 🎮 How to Use the Dashboard

### Starting the Bot
1. Go to the **Control** section
2. Choose mode:
   - **Paper Trading** - Simulated trades (no real money)
   - **Live Trading** - Real trades via Dhan API
3. Click **Start Bot**

### Checking Status
- **State** - Shows if bot is running/idle
- **Signals** - Shows current RSI, EMA, Breakout status
- **Portfolio** - Shows your money and P&L

### Changing Settings
1. Go to **Config** section
2. Modify values like:
   - `sl_pct` (Stop Loss %) - Default: 10
   - `tp_pct` (Take Profit %) - Default: 50
   - `max_daily_loss` - Default: 1000
3. Click **Save Config**

---

## 📋 Configuration Options Explained

| Setting | Default | What it does |
|---------|---------|--------------|
| `sl_pct` | 10 | Stop Loss percentage (exit if loss > 10%) |
| `tp_pct` | 50 | Take Profit percentage (exit if profit > 50%) |
| `max_daily_loss` | 1000 | Stop trading if you lose more than ₹1000 in a day |
| `rsi_period` | 14 | RSI lookback period |
| `ma_fast` | 5 | Fast EMA period |
| `ma_slow` | 20 | Slow EMA period |
| `breakout_bars` | 30 | Breakout lookback period |
| `signal_logic` | "2of3" | How signals combine (AND/OR/2of3) |

---

## ⚠️ Important Rules

1. **Market Hours:** Bot only trades between 9:20 AM - 2:30 PM
2. **Expiry Day:** No new trades after 3:00 PM on Tuesdays (NIFTY weekly expiry)
3. **Force Exit:** All positions closed at 3:15 PM daily
4. **Token Expiry:** Dhan tokens expire every 24 hours - renew via dashboard or automation scripts

---

## 🔧 Troubleshooting

### "Module not found" error
```bash
# Reinstall all packages
pip install -r nifty_bot/requirements.txt
```

### "Connection refused" error
- Make sure the bot is running: `python nifty_bot/app.py`
- Check if port 5000 is available

### Dhan API errors
- Verify your access token is valid
- Check your IP is whitelisted in Dhan dashboard
- Token might be expired - generate a new one

### Bot not making trades
- Check market hours (9:20 AM - 2:30 PM)
- Verify signals are showing (not all neutral)
- Check config.json has valid settings

---

## 📞 Support

For issues or questions:
- Check the logs in `nifty_bot/logs/`
- Review `data/config.json` settings
- Verify Dhan API credentials are correct

---

## ⚖️ Disclaimer

> **Warning:** This bot is for educational purposes only. Trading options involves substantial risk. Always test thoroughly in paper trading mode before using real money. The author is not responsible for any financial losses.

---

**Happy Trading! 🚀**