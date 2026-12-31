from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
APP_SOURCE = (ROOT / "nifty_bot" / "app.py").read_text(encoding="utf-8")


def test_flask_debug_is_disabled_by_default():
    assert 'os.getenv("FLASK_DEBUG", "0")' in APP_SOURCE
    assert 'host=os.getenv("ALGO_NIFTY_HOST", "127.0.0.1")' in APP_SOURCE


def test_cors_origins_are_configurable_and_not_wildcard_by_default():
    assert "ALGO_NIFTY_ALLOWED_ORIGINS" in APP_SOURCE
    assert "http://127.0.0.1:5000,http://localhost:5000" in APP_SOURCE
    assert 'CORS(app)' not in APP_SOURCE


def test_no_jwt_like_tokens_are_committed_in_python_sources():
    token_pattern = re.compile(
        r"eyJ[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}"
    )
    for path in ROOT.rglob("*.py"):
        if any(part in {".venv", "venv", "__pycache__"} for part in path.parts):
            continue
        source = path.read_text(encoding="utf-8", errors="ignore")
        assert not token_pattern.search(source), f"JWT-like token found in {path.relative_to(ROOT)}"


def test_runtime_logs_and_local_data_are_ignored():
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "*.log" in ignore
    assert "data/" in ignore
    assert ".env" in ignore
