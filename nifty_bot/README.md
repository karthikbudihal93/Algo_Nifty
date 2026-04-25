# Nifty Options Algo Bot 🚀

A local Flask-based algorithmic trading bot for Nifty Options using the Dhan API.

## Features
- Buy CE (Call) or PE (Put) based on trend signals
- Three signals: RSI, EMA crossover, Price breakout
- Backtesting engine with equity curve and trade log
- Paper trading mode with live P&L tracking
- **Expiry rule: No new trades after 3:00 PM on every Tuesday (NIFTY weekly expiry)**
- Full web dashboard at http://localhost:5000

## Quick Start

### 1. Dhan API Setup
- Login at [dhanhq.co](https://dhanhq.co)
- Go to My Account → API Section
- Generate API credentials (Client ID and Access Token)
- **Important:** Add your home IP to the "IP Whitelist" (check your IP at [whatismyip.com](https://whatismyip.com))
- **Note:** Access tokens expire every 24 hours. The bot will detect expired tokens and alert you to generate a new one.
- Click Save

### 2. Install dependencies
```bash
pip install flask flask-cors dhanhq pandas ta
```

### 3. Run the server
```bash
python app.py
```

### 4. Open dashboard
Go to: http://localhost:5000
### 4. Configure Dhan Credentials (for live trading)
- In the dashboard at http://localhost:5000, go to the **Config** section
- Set `dhan_client_id` and `dhan_access_token`
- When the token expires (every 24 hours), update the `dhan_access_token` with a new one from Dhan's website
---

## Strategy Logic

### Signals
| Signal | Bullish (BUY CE) | Bearish (BUY PE) |
|--------|-----------------|-----------------|
| RSI | RSI < 30 (oversold) | RSI > 70 (overbought) |
| EMA crossover | Fast EMA > Slow EMA | Fast EMA < Slow EMA |
| Breakout | Price > 20-bar high | Price < 20-bar low |

### Combination logic (default: 2 of 3)
At least 2 out of 3 signals must agree before a trade is placed.

### Risk management
- Stop loss: 20% of premium
- Target: 40% of premium
- Trailing stop loss: 10%
- Max daily loss: ₹5,000 (configurable)

---

## Expiry Rules
- **NIFTY weekly expiry = every Thursday**
- After 3:00 PM on Thursday → no new trades
- Any open position is force-exited at 3:00 PM on Thursday
- This is hardcoded in `get_blocked_reason()` in app.py

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/` | Dashboard UI |
| GET | `/api/state` | Bot state + signals |
| GET | `/api/trades` | Trade log |
| GET | `/api/config` | Current config |
| POST | `/api/config` | Update config |
| POST | `/api/bot/start` | Start bot |
| POST | `/api/bot/stop` | Stop bot |
| POST | `/api/bot/reset` | Reset paper P&L |
| POST | `/api/backtest` | Run backtest |

---

## Going Live (after paper trading)

1. Set `PAPER_TRADE = False` in app.py (search for it)
2. Add real Dhan credentials in the Dhan Setup tab
3. Replace `simulate_price_tick()` with real Dhan market data calls
4. Replace `place_order()` placeholder with `dhan.place_order()`

### Dhan order example:
```python
dhan.place_order(
    security_id='13',       # NIFTY index
    exchange_segment='NSE_FNO',
    transaction_type='BUY',
    quantity=75,            # 1 lot
    order_type='MARKET',
    product_type='INTRADAY',
    price=0
)
```

---

## File structure
```
nifty_bot/
├── app.py              # Flask server + bot engine
├── requirements.txt    # Python dependencies
├── README.md
├── templates/
│   └── index.html      # Dashboard UI
├── data/
│   └── config.json     # Strategy config (auto-created)
└── logs/
    └── trades.json     # Trade history (auto-created)
```
