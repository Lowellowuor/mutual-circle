"""Phase P6 deployment artifact & dual-process configuration tests."""

import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"


def test_dockerfile_multistage_and_non_root():
    df = (BACKEND_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert "AS builder" in df
    assert "AS runtime" in df
    assert "USER mtc" in df
    assert "uvicorn mtc.main:app" in df
    assert "/health" in df


def test_procfile_defines_web_and_worker():
    pf = (BACKEND_DIR / "Procfile").read_text(encoding="utf-8")
    assert "web:" in pf and "mtc.main:app" in pf
    assert "worker:" in pf and "scripts/run_worker.py" in pf


def test_railway_and_fly_configs_parse_and_target_dockerfile():
    railway = tomllib.loads((REPO_ROOT / "railway.toml").read_text(encoding="utf-8"))
    assert railway["build"]["dockerfilePath"] == "backend/Dockerfile"
    assert railway["deploy"]["healthcheckPath"] == "/health"

    fly = tomllib.loads((REPO_ROOT / "fly.toml").read_text(encoding="utf-8"))
    assert fly["build"]["dockerfile"] == "backend/Dockerfile"
    assert "app" in fly["processes"]
    assert "worker" in fly["processes"]
    assert "scripts/run_worker.py" in fly["processes"]["worker"]


def test_docker_compose_defines_postgres_api_and_worker():
    dc = (REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for service in ("postgres:", "api:", "worker:"):
        assert service in dc
    assert "scripts/run_worker.py" in dc


def test_uvicorn_never_reads_forwarded_headers_itself():
    """It would change the peer address before TRUSTED_PROXIES is applied.

    fly.toml and railway.toml have their own start commands, so the image also
    switches it off with the environment variable.
    """
    df = (BACKEND_DIR / "Dockerfile").read_text(encoding="utf-8")
    assert 'FORWARDED_ALLOW_IPS=""' in df
    assert "--no-proxy-headers" in df.rsplit("CMD", 1)[1]
    web = (BACKEND_DIR / "Procfile").read_text(encoding="utf-8").splitlines()[0]
    assert "--no-proxy-headers" in web
    for name in ("fly.toml", "railway.toml"):
        assert "FORWARDED_ALLOW_IPS" not in (REPO_ROOT / name).read_text(encoding="utf-8")
