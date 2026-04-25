"""
Historical Data Downloader (Yahoo Finance)
Downloads 2 years of Nifty data for backtesting
Run: python download_historical_data.py
"""
import os
import sys
import logging
import datetime
import pandas as pd
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Try to import yfinance
try:
    import yfinance as yf
    YFINANCE_AVAILABLE = True
except ImportError:
    YFINANCE_AVAILABLE = False
    print("WARNING: yfinance not installed. Run: pip install yfinance")

from app import get_atm_strike

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# Configuration
START_DATE = "2024-04-01"  # 2 years back from April 2026
END_DATE = "2026-04-23"
OUTPUT_DIR = Path("data/historical")
SPOT_OUTPUT_FILE = OUTPUT_DIR / "nifty_spot_daily.csv"
ATM_OUTPUT_FILE = OUTPUT_DIR / "nifty_atm_daily.csv"

def ensure_dirs():
    """Create output directories"""
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

def download_nifty_daily_data_yahoo():
    """Download daily Nifty 50 spot data from Yahoo Finance"""
    logger.info(f"Downloading Nifty daily data from Yahoo Finance ({START_DATE} to {END_DATE})...")
    
    if not YFINANCE_AVAILABLE:
        logger.error("yfinance not available")
        return pd.DataFrame()
    
    try:
        ticker = yf.Ticker("^NSEI")
        hist = ticker.history(start=START_DATE, end=END_DATE)
        
        if hist.empty:
            logger.warning("No data returned from Yahoo Finance")
            return pd.DataFrame()
        
        # Reset index and rename columns
        df = hist.reset_index()
        df = df.rename(columns={
            'Date': 'timestamp',
            'Open': 'open',
            'High': 'high',
            'Low': 'low',
            'Close': 'close',
            'Volume': 'volume'
        })
        
        # Convert timestamp to datetime
        if df['timestamp'].dt.tz is not None:
            df['timestamp'] = df['timestamp'].dt.tz_localize(None)
        
        df['timestamp'] = pd.to_datetime(df['timestamp'])
        df = df.sort_values('timestamp')
        
        # Add ATM strike column
        df['atm_strike'] = df['close'].apply(lambda x: get_atm_strike(x))
        
        # Save to CSV
        df.to_csv(SPOT_OUTPUT_FILE, index=False)
        logger.info(f"Saved {len(df)} daily records to {SPOT_OUTPUT_FILE}")
        
        # Also save ATM data
        atm_df = df[['timestamp', 'open', 'high', 'low', 'close', 'volume', 'atm_strike']].copy()
        atm_df.to_csv(ATM_OUTPUT_FILE, index=False)
        logger.info(f"Saved ATM data to {ATM_OUTPUT_FILE}")
        
        return df
        
    except Exception as e:
        logger.error(f"Error downloading data from Yahoo: {e}")
        return pd.DataFrame()

def process_all_dates():
    """Main function to download all historical data"""
    ensure_dirs()
    
    # Download spot data from Yahoo Finance
    spot_df = download_nifty_daily_data_yahoo()
    
    if spot_df.empty:
        logger.error("Failed to download spot data")
        return
    
    logger.info(f"Successfully downloaded {len(spot_df)} days of Nifty data")
    logger.info(f"Date range: {spot_df['timestamp'].min()} to {spot_df['timestamp'].max()}")
    logger.info(f"Output files:")
    logger.info(f"  - Spot data: {SPOT_OUTPUT_FILE}")
    logger.info(f"  - ATM data: {ATM_OUTPUT_FILE}")

if __name__ == "__main__":
    print("=" * 60)
    print("Historical Data Downloader (Yahoo Finance)")
    print("=" * 60)
    print(f"Date range: {START_DATE} to {END_DATE}")
    print(f"Output: {OUTPUT_DIR}")
    print()
    
    if not YFINANCE_AVAILABLE:
        print("ERROR: yfinance not installed")
        print("Please run: pip install yfinance")
        sys.exit(1)
    
    print("Starting download from Yahoo Finance...")
    print()
    
    process_all_dates()
    
    print()
    print("=" * 60)
    print("Download complete!")
    print("=" * 60)