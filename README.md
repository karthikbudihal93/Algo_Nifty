# Nifty Options Bot

This is a local web server for a NIFTY options trading bot.

In simple words: the bot watches market data, checks a few trading rules, decides whether the market looks bullish, bearish, or neutral, and shows everything on a browser dashboard.

Think of it like a school student doing homework:

1. The student reads the question. The bot reads market prices.
2. The student checks formulas. The bot checks RSI, moving averages, breakout, and pullback rules.
3. The student writes an answer. The bot writes a signal like `bullish`, `bearish`, or `neutral`.
4. The teacher checks the notebook later. You check the dashboard, trade log, and backtest results.

The dashboard runs at:

```text
http://127.0.0.1:5000
```

## What This Bot Does

- Runs a Flask web server.
- Shows a browser dashboard.
- Stores settings in `data/config.json`.
- Reads and saves market data CSV files under `data/`.
- Uses Dhan API credentials when live Dhan data or live orders are enabled.
- Supports paper mode for testing without real broker orders.
- Supports live mode, but only use it after testing carefully.
- Runs backtests from stored option archive data.
- Has helper PowerShell scripts to start, stop, and schedule the server on Windows.

## Bot Architecture, Explained Simply

The project has four big parts.

### 1. Backend Brain

File:

```text
nifty_bot/app.py
```

This is the main brain of the bot.

It does these jobs:

- Starts the Flask server.
- Creates API endpoints for the dashboard.
- Loads and saves config.
- Connects to Dhan when credentials are present.
- Collects market data.
- Calculates trading signals.
- Runs paper/live bot logic.
- Runs backtests.
- Saves trade logs.

If the project was a human body, this file would be the brain.

### 2. Frontend Face

File:

```text
nifty_bot/templates/index.html
```

This is the dashboard you see in the browser.

It shows:

- Current bot status.
- Paper/live mode.
- NIFTY price.
- Signals.
- Open position.
- Trades.
- Config fields.
- Backtest controls and results.
- Dhan connection status.

If `app.py` is the brain, this file is the face and control panel.

### 3. Data Memory

Folder:

```text
data/
```

This folder is created and used by the app.

It can contain:

- `config.json` for bot settings.
- `nifty_spot_5m.csv` for 5-minute NIFTY spot data.
- `nifty_atm_5m.csv` for ATM option data.
- `nifty_50_daily.csv` for daily historical data.
- `dhan/security_id_list.csv` for Dhan instrument mapping.
- `dhan/options/` for archived option candles.

This folder is like the bot's notebook.

### 4. Automation Helpers

Folder:

```text
automation/
```

This folder has Windows PowerShell scripts for common work.

Important scripts:

- `start_nifty_server.ps1` starts the server in the background.
- `stop_nifty_server.ps1` stops the background server.
- `register_nifty_schedule.ps1` registers scheduled start/stop tasks.
- `generate_dhan_token.ps1` and `.py` help with Dhan token generation.
- `renew_dhan_token.ps1` and `.py` help with Dhan token renewal.

These scripts are like buttons that do repeated work for you.

## Project Structure

```text
nifty_options_bot/
|-- automation/
|   |-- start_nifty_server.ps1
|   |-- stop_nifty_server.ps1
|   |-- register_nifty_schedule.ps1
|   |-- generate_dhan_token.py
|   |-- generate_dhan_token.ps1
|   |-- renew_dhan_token.py
|   `-- renew_dhan_token.ps1
|
|-- nifty_bot/
|   |-- app.py
|   |-- requirements.txt
|   |-- README.md
|   `-- templates/
|       `-- index.html
|
|-- data/
|   |-- config.json
|   `-- dhan/
|
|-- logs/
|   `-- trades.json
|
|-- .gitignore
`-- README.md
```

Note: `data/` and `logs/` may not exist on a fresh clone. The app creates required folders when it starts.

## How the Signal Logic Works

The bot checks market rules.

Main rule types:

- RSI: checks if price looks too high or too low.
- Moving average: checks short trend versus long trend.
- Breakout: checks if price breaks above recent high or below recent low.
- Pullback: checks if price returns near trend after moving away.

Then the bot combines signals and chooses a final direction:

- `bullish`: market looks upward.
- `bearish`: market looks downward.
- `neutral`: market is unclear, so wait.

## Paper Mode vs Live Mode

### Paper Mode

Paper mode is practice mode.

It lets you test the bot without placing real broker orders. Use this first.

### Live Mode

Live mode can use Dhan and real broker actions.

Only use live mode after:

- The dashboard works.
- Dhan connection works.
- Backtests make sense.
- Paper mode behavior looks correct.
- You understand the risk settings.

Trading has financial risk. Do not run live mode casually.

## Setup on a New Windows System

### 1. Install Git

Install Git for Windows:

```text
https://git-scm.com/download/win
```

After installation, open PowerShell and check:

```powershell
git --version
```

### 2. Install Python

Install Python 3.11 or newer:

```text
https://www.python.org/downloads/
```

During installation, tick:

```text
Add Python to PATH
```

Then check:

```powershell
python --version
```

### 3. Clone the Repository

Choose a folder where you want the project. Example:

```powershell
cd C:\Users\Admin\Downloads
git clone https://github.com/karthikbudihal93/Algo_Nifty.git nifty_options_bot
cd nifty_options_bot
```

If your repository URL is different, replace the GitHub URL with the correct one.

### 4. Create a Virtual Environment

Run this from the project root:

```powershell
python -m venv .venv
```

This creates a private Python environment for this bot.

### 5. Activate the Virtual Environment

PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

If PowerShell blocks the script, run this once:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Then activate again:

```powershell
.\.venv\Scripts\Activate.ps1
```

### 6. Install Python Packages

Run:

```powershell
python -m pip install --upgrade pip
pip install -r .\nifty_bot\requirements.txt
```

## How to Run the Server

Use this simple method first.

From the project root:

```powershell
.\.venv\Scripts\Activate.ps1
python .\nifty_bot\app.py
```

Then open this in your browser:

```text
http://127.0.0.1:5000
```

You can also use:

```text
http://localhost:5000
```

## How to Stop the Server

If you started it with:

```powershell
python .\nifty_bot\app.py
```

press:

```text
Ctrl + C
```

in the same PowerShell window.

## How to Pull Latest Code and Run Again

If the project is already on your system, go to the project folder:

```powershell
cd C:\Users\Admin\Downloads\nifty_options_bot
```

Pull the latest code:

```powershell
git pull
```

Activate Python environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

Install any new packages:

```powershell
pip install -r .\nifty_bot\requirements.txt
```

Run the server:

```powershell
python .\nifty_bot\app.py
```

Open:

```text
http://127.0.0.1:5000
```

## Run with Automation Scripts

The automation scripts expect `.venv` to exist in the project root.

Start the server in the background:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\automation\start_nifty_server.ps1
```

Stop the background server:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\automation\stop_nifty_server.ps1
```

Register scheduled start/stop tasks:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\automation\register_nifty_schedule.ps1
```

The schedule script is for running the bot automatically on market days. Check the script before using it so you know the exact start and stop times.

## Dhan Setup

For Dhan connection, you need:

- Dhan client ID.
- Dhan access token.

You can enter these from the dashboard config section, or place them in:

```text
data/config.json
```

The app reads config from the repo root `data/config.json`.

The app also has token renewal helper logic and scripts, but keep brokerage credentials under your control. Test Dhan connection from the dashboard before using live mode.

## Useful API Endpoints

The browser dashboard uses these endpoints:

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/` | Dashboard page |
| GET | `/api/state` | Current bot state and signals |
| GET | `/api/dhan/status` | Dhan connection/token status |
| GET | `/api/data/atm` | ATM candle data |
| GET | `/api/trades` | Trade log |
| GET | `/api/config` | Current config |
| POST | `/api/config` | Save config |
| POST | `/api/test_connection` | Test Dhan connection |
| POST | `/api/bot/start` | Start bot |
| POST | `/api/bot/stop` | Stop bot |
| POST | `/api/bot/reset` | Reset bot state/trades |
| POST | `/api/backtest` | Run backtest |
| GET | `/api/backtest/results` | Last backtest result |

## Safe First-Time Checklist

Follow this order on a new system:

1. Install Git.
2. Install Python.
3. Clone the repo.
4. Create `.venv`.
5. Install requirements.
6. Run the server.
7. Open the dashboard.
8. Use paper mode.
9. Check config and signals.
10. Run backtests.
11. Add Dhan credentials.
12. Test Dhan connection.
13. Only then consider live mode.

## Troubleshooting

### Dashboard Does Not Open

Check:

- The server command is still running.
- You opened `http://127.0.0.1:5000`.
- Port `5000` is not already used by another program.
- You installed requirements inside `.venv`.

### `python` Is Not Recognized

Python is not on PATH.

Fix:

- Reinstall Python.
- Tick `Add Python to PATH`.
- Open a new PowerShell window.

### Activation Script Is Blocked

Run:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Then:

```powershell
.\.venv\Scripts\Activate.ps1
```

### Dhan Does Not Connect

Check:

- `dhan_client_id`.
- `dhan_access_token`.
- Token expiry.
- Dhan API access.
- IP whitelist, if required by your Dhan setup.

### Backtest Does Not Work

Check:

- `data/dhan/security_id_list.csv` exists.
- Option archive files exist under `data/dhan/options/`.
- Candle CSV files have valid date/time and price columns.

## Important Warning

This bot can affect trading decisions.

Start in paper mode. Understand the settings. Do not use live mode until you know exactly what the bot is doing.


## Security and safe deployment

The Flask server binds to `127.0.0.1` by default, runs with debug mode disabled, and restricts API CORS origins to local dashboard origins. These defaults reduce accidental network exposure; they are not a substitute for authentication.

Configuration can be adjusted with environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `ALGO_NIFTY_HOST` | `127.0.0.1` | Interface used by the Flask server |
| `ALGO_NIFTY_PORT` | `5000` | Local server port |
| `FLASK_DEBUG` | `0` | Set to `1` only for local development |
| `ALGO_NIFTY_ALLOWED_ORIGINS` | `http://127.0.0.1:5000,http://localhost:5000` | Comma-separated browser origins allowed by CORS |

Do not expose the Flask development server directly to the public internet. For remote access, use a private network or VPN and an authenticated reverse proxy. Do not enable debug mode on an internet-facing host.

Never commit broker credentials, access tokens, account data, local configuration, or runtime logs. If a credential is committed, treat it as compromised: revoke or rotate it. Removing a file in a later commit does not remove it from Git history.

## Development and tests

Install development dependencies:

```bash
python -m pip install -r requirements-dev.txt
```

Run the initial repository safety tests and Python syntax compilation:

```bash
python -m compileall -q nifty_bot automation tests
pytest -q
```

GitHub Actions runs these checks for pushes to the main development branches and pull requests.

See [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidelines and [SECURITY.md](SECURITY.md) for vulnerability reporting.

## Project licence

No licence has been added yet. Until the maintainer chooses and adds a licence, do not assume that the source code may be reused, modified, or redistributed.
