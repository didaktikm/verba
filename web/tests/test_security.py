import os
import subprocess
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parents[1]


def _env(tmp_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.update(ACCESS_USERS="verba:test", CACHE_PATH="", DB_PATH=str(tmp_path / "verba.sqlite"))
    return env


def test_users_without_session_secret_are_rejected(tmp_path):
    env = _env(tmp_path)
    env.pop("SESSION_SECRET", None)
    result = subprocess.run([sys.executable, "-c", "import app.main"], cwd=WEB, env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode != 0
    assert "SESSION_SECRET" in result.stderr


def test_client_ip_ignores_spoofed_forwarded_for(tmp_path):
    env = _env(tmp_path)
    env["SESSION_SECRET"] = "test"
    script = (
        "from starlette.requests import Request\n"
        "import app.main as m\n"
        "scope = {'type': 'http', 'method': 'GET', 'path': '/',"
        " 'headers': [(b'x-forwarded-for', b'203.0.113.1')],"
        " 'client': ('198.51.100.7', 1234), 'scheme': 'https',"
        " 'server': ('test', 80), 'http_version': '1.1',"
        " 'query_string': b'', 'root_path': ''}\n"
        "assert m.client_ip(Request(scope)) == '198.51.100.7'\n"
    )
    result = subprocess.run([sys.executable, "-c", script], cwd=WEB, env=env,
                            capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
