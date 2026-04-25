import json
import os
from pathlib import Path

import pyotp
import requests


ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "data" / "config.json"
GENERATE_URL = "https://auth.dhan.co/app/generateAccessToken"


def load_config():
    if not CONFIG_PATH.exists():
        raise SystemExit(f"Missing config file: {CONFIG_PATH}")
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def save_config(cfg):
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def main():
    cfg = load_config()
    client_id = str(cfg.get("dhan_client_id", "")).strip() or os.environ.get("DHAN_CLIENT_ID", "").strip()
    pin = os.environ.get("DHAN_PIN", "").strip()
    totp_secret = os.environ.get("DHAN_TOTP_SECRET", "").strip().replace(" ", "")

    if not client_id:
        raise SystemExit("Missing Dhan client ID in config or DHAN_CLIENT_ID env var.")
    if not pin:
        raise SystemExit("Missing DHAN_PIN environment variable.")
    if not totp_secret:
        raise SystemExit("Missing DHAN_TOTP_SECRET environment variable.")

    totp = pyotp.TOTP(totp_secret).now()
    resp = requests.post(
        f"{GENERATE_URL}?dhanClientId={client_id}&pin={pin}&totp={totp}",
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    access_token = data.get("accessToken")
    if not access_token:
        raise SystemExit(f"Generate token response did not include accessToken: {data}")

    cfg["dhan_client_id"] = client_id
    cfg["dhan_access_token"] = access_token
    save_config(cfg)

    print(f"Generated access token and updated {CONFIG_PATH}")
    print(f"Expiry: {data.get('expiryTime', 'unknown')}")


if __name__ == "__main__":
    main()
