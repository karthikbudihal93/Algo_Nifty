# Nifty Options Bot

This project is a local web app that watches NIFTY market data, creates trading signals, and shows them in a dashboard.

Think of it like this:

- The bot is the "brain".
- The dashboard is the "face".
- The CSV/data files are the "memory".
- Dhan is the "broker connection".

If you are in school, imagine a student who:

1. looks at the market every few minutes,
2. checks a few rules,
3. decides "up", "down", or "wait",
4. writes everything in a notebook.

That is basically what this bot does.

## What the Bot Does

- Reads NIFTY price data
- Builds signals using RSI, moving averages, and breakout logic
- Shows the result on a dashboard at `http://127.0.0.1:5000`
- Supports paper mode and real mode in the UI
- Stores config, market data, and trade logs on disk
- Runs historical backtests using stored archive data

## Simple Architecture

There are 4 main parts:

1. `nifty_bot/app.py`
   This is the main backend. It runs the Flask server, handles APIs, runs the bot loop, and calculates signals.

2. `nifty_bot/templates/index.html`
   This is the frontend dashboard. It shows prices, trades, config, backtests, and the paper/real mode toggle.

3. `data/`
   This folder stores your real working data:
   - `config.json` for settings
   - market CSV files
   - Dhan security master and option archives

4. `automation/`
   This folder stores helper scripts:
   - start/stop server scripts
   - Windows Task Scheduler registration scripts
   - Dhan token helper scripts

## Project Structure

```text
nifty_options_bot/
|-- automation/
|   |-- start_nifty_server.ps1
|   |-- stop_nifty_server.ps1
|   |-- register_nifty_schedule.ps1
|   |-- generate_dhan_token.py
|   |-- renew_dhan_token.py
|
|-- data/
|   |-- config.json
|   |-- nifty_spot_5m.csv
|   |-- nifty_atm_5m.csv
|   `-- dhan/
|
|-- logs/
|
|-- nifty_bot/
|   |-- app.py
|   |-- requirements.txt
|   `-- templates/
|       `-- index.html
|
|-- .gitignore
`-- README.md
```

## How the Bot Thinks

The bot checks these signal families:

- RSI
  - tells whether price looks too hot or too cold
- EMA / moving average crossover
  - tells whether short-term price is above or below longer-term trend
- Breakout
  - tells whether price is breaking above highs or below lows

Then it combines them and gives one final answer:

- `bullish`
- `bearish`
- `neutral`

## Paper Mode vs Real Mode

- Paper mode:
  Uses stored/simulated behavior for testing logic without placing real broker orders.

- Real mode:
  Uses the live Dhan data path in the app.

Important:
- The UI now has a mode toggle.
- Real trading should only be used after you fully verify Dhan setup, token flow, and order logic.

## Setup on a New System

### 1. Install Python

Install Python 3.11+ from the official Python website.

During install on Windows, enable:

- `Add Python to PATH`

### 2. Clone the Repository

```powershell
git clone https://github.com/karthikbudihal93/Algo_Nifty.git
cd Algo_Nifty
```

If your local folder name is different, use that folder instead.

### 3. Create a Virtual Environment

```powershell
python -m venv .venv
```

### 4. Activate the Virtual Environment

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Windows Command Prompt:

```bat
.venv\Scripts\activate.bat
```

### 5. Install Dependencies

```powershell
pip install -r .\nifty_bot\requirements.txt
pip install dhanhq requests yfinance pyotp
```

## First Run

From the repo root:

```powershell
cd C:\Users\Admin\Downloads\nifty_options_bot
.venv\Scripts\Activate.ps1
python .\nifty_bot\app.py
```

Then open:

```text
http://127.0.0.1:5000
```

## How to Pull Latest Code Later

If this repo already exists on your PC and you want the latest code:

```powershell
cd C:\Users\Admin\Downloads\nifty_options_bot
git pull origin master
```

Then run the server again:

```powershell
.venv\Scripts\Activate.ps1
python .\nifty_bot\app.py
```

## How to Run the Server with the Automation Scripts

Start manually:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\automation\start_nifty_server.ps1
```

Stop manually:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\automation\stop_nifty_server.ps1
```

Register weekday schedule:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\automation\register_nifty_schedule.ps1
```

Current schedule design:

- Start at 8:00 AM on weekdays
- Stop at 4:00 PM on weekdays

## Dhan Setup

You need:

- Dhan client ID
- Dhan access token

These are stored in:

- `data/config.json`

The app reads config from repo-root `data/config.json`, not from `nifty_bot/data/`.

## About Access Token Regeneration

Use Dhan's official SDK/API flows only.

There are 2 supported models:

1. OAuth / consent flow
2. PIN + TOTP flow

Important notes:

- I am not using your brokerage secrets on your behalf.
- A 1-minute token regeneration loop is not a good design for this bot.
- Tokens should be refreshed only as required by Dhan's real expiry rules.
- If you want unattended local generation, keep it on your own machine using official Dhan flows and your own rotated secrets.

Existing helper scripts in `automation/` can be adapted for local token handling, but they should remain under your control.

## Useful Files

- [`nifty_bot/app.py`](C:\Users\Admin\Downloads\nifty_options_bot\nifty_bot\app.py)
- [`nifty_bot/templates/index.html`](C:\Users\Admin\Downloads\nifty_options_bot\nifty_bot\templates\index.html)
- [`data/config.json`](C:\Users\Admin\Downloads\nifty_options_bot\data\config.json)
- [`automation/start_nifty_server.ps1`](C:\Users\Admin\Downloads\nifty_options_bot\automation\start_nifty_server.ps1)
- [`automation/register_nifty_schedule.ps1`](C:\Users\Admin\Downloads\nifty_options_bot\automation\register_nifty_schedule.ps1)

## Safe Order of Use

If this is a fresh setup, follow this order:

1. Clone repo
2. Create `.venv`
3. Install requirements
4. Start server
5. Open dashboard
6. Test in paper mode
7. Verify backtest and data screens
8. Add Dhan credentials
9. Only then think about real mode

## Troubleshooting

### The dashboard does not open

Check:

- server is running
- port `5000` is free
- you started from the repo root or used the provided scripts

### Backtest fails

Check:

- `data/dhan/` exists
- archive CSV files exist
- security master file exists in `data/dhan/security_id_list.csv`

### Dhan is disconnected

Check:

- client ID in `data/config.json`
- access token in `data/config.json`
- token expiry
- IP whitelist in Dhan if required

## Final Warning

This project can influence live trading decisions.

Use paper mode first.
Understand every setting before using real mode.
Do not rely on automation you do not understand.
