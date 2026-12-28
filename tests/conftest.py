from datetime import UTC, datetime, timedelta

import pytest

from compkeeper import core
from compkeeper.adapter import FakeAdapter, Sample
from compkeeper.config import Config, write_default
from compkeeper.store import Store

START = datetime(2026, 3, 10, 12, 0, tzinfo=UTC)


class Env:
    """A project folder + fake Kaggle + a clock the test can move."""

    def __init__(self, root, reserve=0, allow_submit=True, max_daily=5):
        self.root = root
        self.clock = {"t": START}
        self.fake = FakeAdapter(now=lambda: self.clock["t"], max_daily=max_daily)
        self.fake.sample_value = Sample(["id", "label"], 3)
        self.cfg = Config("example-comp", root, reserve=reserve, allow_submit=allow_submit)
        write_default(root, "example-comp")
        self.open()

    def open(self):
        """(Re)open the store, like a fresh process would."""
        self.ctx = core.Context(self.cfg, self.fake, Store(self.cfg.db_path), now=lambda: self.clock["t"])
        return self.ctx

    def csv(self, name="p.csv", text=None):
        """Write a valid 3-row CSV. Content differs per file name, because ck identifies a submission by content."""
        text = f"id,label\n1,{name}\n2,1\n3,0\n" if text is None else text
        (self.root / name).write_text(text, encoding="utf-8")
        return str(self.root / name)

    def advance(self, **kw):
        self.clock["t"] += timedelta(**kw)


@pytest.fixture(autouse=True)
def no_real_user_config(tmp_path_factory, monkeypatch):
    """Tests never read the user.toml or the .ck state folder of whoever runs them."""
    monkeypatch.setenv("CK_USER_CONFIG", str(tmp_path_factory.mktemp("userconf") / "user.toml"))
    monkeypatch.delenv("CK_STATE_DIR", raising=False)
    monkeypatch.delenv("CK_OFFLINE", raising=False)
    monkeypatch.delenv("CK_JSON", raising=False)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


@pytest.fixture
def make_env(tmp_path):
    return lambda **kw: Env(tmp_path, **kw)


@pytest.fixture(autouse=True)
def no_real_scheduler(monkeypatch):
    """Tests never ask the real Task Scheduler, launchd or systemd anything."""
    import subprocess

    from compkeeper import service

    monkeypatch.setattr(service, "_run", lambda cmd: subprocess.CompletedProcess(cmd, 1, "", "not installed"))


@pytest.fixture(autouse=True)
def no_real_ck_on_path(monkeypatch):
    """ck doctor runs `ck --version`; tests stub it so they don't depend on what's installed."""
    from compkeeper import doctor

    monkeypatch.setattr(doctor, "_path_ck", lambda found: doctor._item("ck on PATH", "ok", found))
