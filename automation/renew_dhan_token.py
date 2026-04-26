import json
from pathlib import Path

import requests

try:
    from dhanhq import DhanLogin
except ImportError:
    DhanLogin = None


ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "data" / "config.json"
RENEW_URL = "https://api.dhan.co/v2/RenewToken"


def load_config():
    if not CONFIG_PATH.exists():
        raise SystemExit(f"Missing config file: {CONFIG_PATH}")
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def save_config(cfg):
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def main():
    cfg = load_config()
    client_id = str(cfg.get("dhan_client_id", "")).strip()
    access_token = str(cfg.get("dhan_access_token", "")).strip()
    if not client_id or not access_token:
        raise SystemExit("Config must contain dhan_client_id and dhan_access_token.")

    if DhanLogin is not None:
        data = DhanLogin(client_id).renew_token(access_token)
    else:
        resp = requests.get(
            RENEW_URL,
            headers={
                "access-token": access_token,
                "dhanClientId": client_id,
            },
            timeout=30,
        )
        resp.raise_for_status()
        data = resp.json()

    if isinstance(data, str):
        data = {"accessToken": data}

    new_token = data.get("token") or data.get("accessToken") or data.get("access_token")
    if not new_token:
        raise SystemExit(f"RenewToken response did not include accessToken: {data}")

    cfg["dhan_access_token"] = new_token
    save_config(cfg)
    expiry = data.get("expiryTime", "unknown")
    print(f"Renewed token and updated {CONFIG_PATH}")
    print(f"Expiry: {expiry}")


if __name__ == "__main__":
    main()
