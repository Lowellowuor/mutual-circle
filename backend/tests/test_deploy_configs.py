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


def _load_compose() -> dict:
    """Parse docker-compose.yml, refusing duplicate keys as `docker compose` does."""
    import yaml

    class Strict(yaml.SafeLoader):
        pass

    def mapping(loader, node):
        keys = [loader.construct_object(k) for k, _ in node.value]
        duplicates = {k for k in keys if keys.count(k) > 1}
        assert not duplicates, f"duplicate keys {duplicates} at {node.start_mark}"
        return {
            loader.construct_object(k): loader.construct_object(v, deep=True)
            for k, v in node.value
        }

    Strict.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)
    return yaml.load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"), Strict)


def test_docker_compose_is_valid_and_starts_in_order():
    """postgres (healthy) -> migrate (finished) -> api and worker, with no cycle."""
    services = _load_compose()["services"]
    needs = {name: s.get("depends_on", {}) for name, s in services.items()}
    for name, deps in needs.items():
        assert name not in deps, f"{name} depends on itself"
        assert set(deps) <= set(services), f"{name} depends on an unknown service"

    started: list[str] = []
    while len(started) < len(services):
        ready = [n for n in services if n not in started and set(needs[n]) <= set(started)]
        assert ready, f"dependency cycle between {set(services) - set(started)}"
        started += ready
    assert started[:2] == ["postgres", "migrate"]

    healthy = {"condition": "service_healthy"}
    assert "healthcheck" in services["postgres"]
    assert needs["migrate"] == {"postgres": healthy}
    assert services["migrate"]["command"] == ["alembic", "upgrade", "head"]
    for name in ("api", "worker"):
        assert needs[name] == {
            "postgres": healthy,
            "migrate": {"condition": "service_completed_successfully"},
        }


def _run_backup(tmp_path, **env):
    import sys
    if sys.platform == 'win32':
        import pytest
        pytest.skip('backup.sh needs a working bash; Windows WSL here fails with RPC error')
    import os
    import subprocess

    return subprocess.run(
        ["bash", str(BACKEND_DIR / "scripts" / "backup.sh"), str(tmp_path / "out")],
        env={"PATH": os.environ["PATH"], "HOME": str(tmp_path), **env},
        capture_output=True,
        text=True,
        check=False,
    )


def test_backup_refuses_to_fall_back_to_the_app_database_url(tmp_path):
    r = _run_backup(tmp_path, DATABASE_URL_MAIN="postgresql://app:secret-pw@localhost/x")
    assert r.returncode != 0
    assert "DATABASE_URL_BACKUP is not set" in r.stderr
    assert not (tmp_path / "out").exists()


def test_backup_refuses_the_app_user_and_never_prints_the_password(tmp_path):
    import shutil

    import pytest

    if not all(shutil.which(t) for t in ("psql", "pg_dump", "pg_restore")):
        pytest.skip("PostgreSQL client tools are not installed")
    r = _run_backup(
        tmp_path,
        DATABASE_URL_MAIN="postgresql://app:secret-pw@localhost/x",
        DATABASE_URL_BACKUP="postgresql://app:secret-pw@elsewhere/x",
    )
    assert r.returncode != 0
    assert "separate backup role" in r.stderr
    assert "secret-pw" not in r.stdout + r.stderr
    assert not (tmp_path / "out").exists()


def test_backup_refuses_a_role_that_row_security_applies_to(tmp_path):
    """The test database user is an ordinary role, exactly what must be refused."""
    import os
    import shutil

    import pytest

    from mtc.config import settings

    if os.getenv("CI_NO_DB") or not all(
        shutil.which(t) for t in ("psql", "pg_dump", "pg_restore")
    ):
        pytest.skip("needs a database and the PostgreSQL client tools")
    r = _run_backup(tmp_path, DATABASE_URL_BACKUP=settings.database_url_main)
    assert r.returncode != 0
    assert "needs BYPASSRLS" in r.stderr
    assert not (tmp_path / "out").exists()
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
