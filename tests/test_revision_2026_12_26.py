"""Regressions found in the code and interface review of 2026-12-26."""
import importlib
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Barrier

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def accounts(tmp_path, monkeypatch):
    monkeypatch.setenv("LOGORASTER_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DATABASE_URL", "sqlite:///" + str(tmp_path / "test.db").replace("\\", "/"))
    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("SECRET_KEY", "x" * 48)
    sys.modules.pop("accounts", None)
    module = importlib.import_module("accounts")
    module.Base.metadata.create_all(module.engine)
    yield module
    module.engine.dispose()
    sys.modules.pop("accounts", None)


def test_first_simultaneous_requests_from_one_ip_share_the_counter(accounts, monkeypatch):
    """Both requests see no row and try to insert it: it used to be an HTTP 500."""
    workers = 4
    barrier = Barrier(workers, timeout=10)

    class RacingSession(accounts.Session):
        def get(self, *args, **kwargs):
            row = super().get(*args, **kwargs)
            if not self.info.get("raced"):
                self.info["raced"] = True
                barrier.wait()
            return row

    def visit(_):
        with RacingSession(bind=accounts.engine, autoflush=False, expire_on_commit=False) as db:
            attempt = accounts.rate_limit_attempt(db, "guest:ip", accounts.utcnow(), timedelta(hours=1))
            accounts.count_attempt(db, attempt)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(visit, range(workers)))
    with accounts.SessionLocal() as db:
        assert db.get(accounts.LoginAttempt, "guest:ip").count == workers


def test_expired_window_restarts_the_counter(accounts):
    now = accounts.utcnow()
    with accounts.SessionLocal() as db:
        db.add(accounts.LoginAttempt(ip="k", window_started=now - timedelta(hours=2), count=30))
        db.commit()
        assert accounts.rate_limit_attempt(db, "k", now, timedelta(hours=1)).count == 0


def test_mobile_primary_action_has_a_single_click_handler():
    ui = (ROOT / "web" / "ui-aether.js").read_text(encoding="utf-8")
    assert "primary.onclick" not in ui
    listener = ui.split("const action = button('aether-mobile-primary'", 1)[1].split("action.id", 1)[0]
    for target in ("vGenerate", "zGenerate", "playBtn"):
        assert f"$('{target}').click()" in listener


def test_mobile_navigation_stays_hidden_until_signed_in():
    css = (ROOT / "web" / "focus-workspace.css").read_text(encoding="utf-8")
    rule = next(line for line in css.splitlines() if ".aether-bottom-nav{display:grid!important}" in line)
    assert ":not(.aether-auth-active)" in rule
