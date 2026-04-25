import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "data" / "config.json"


def load_config():
    if CONFIG_PATH.exists():
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    return {}


def save_config(cfg):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def main():
    cfg = load_config()
    token = sys.argv[1].strip() if len(sys.argv) > 1 else input("Paste Dhan access token: ").strip()
    if not token:
        raise SystemExit("No token provided.")

    cfg["dhan_access_token"] = token
    save_config(cfg)
    print(f"Saved access token to {CONFIG_PATH}")


if __name__ == "__main__":
    main()
