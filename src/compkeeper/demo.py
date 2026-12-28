# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""Sample data for `ck demo` and for tests. Everything here is invented."""

from __future__ import annotations

import tempfile
from datetime import timedelta
from pathlib import Path

from . import core
from .adapter import FakeAdapter, KernelInfo, NotebookRun, Quota, Sample
from .config import Config
from .store import Store
from .timeutil import utcnow

TEAMS = [
    "Alpha Team",
    "Blue Falcons",
    "Cobalt",
    "Delta Data",
    "Echo Labs",
    "Fern",
    "Gradient Hill",
    "Heron",
    "Ion",
    "Jade",
]


def build_demo(root: Path | None = None, reserve: int = 1) -> core.Context:
    """A context backed by a fake Kaggle with invented teams, scores and submissions."""
    root = root or Path(tempfile.mkdtemp(prefix="ck-demo-"))
    start = utcnow().replace(hour=1, minute=0, second=0, microsecond=0) - timedelta(days=3)
    clock = {"t": start}
    fake = FakeAdapter(now=lambda: clock["t"], max_daily=5)
    fake.sample_value = Sample(["id", "label"], 100)
    fake.quota_value = Quota(7.5, 30.0, 0.0, 20.0, start + timedelta(days=5))
    fake.metric = "AUC"
    fake.notebooks[("alice/demo-notebook", 1)] = NotebookRun("complete", "", ["submission.csv"])
    cfg = Config(competition="example-comp", root=root, reserve=reserve)
    ctx = core.Context(cfg, fake, Store(cfg.db_path), now=lambda: clock["t"])
    base = 0.70
    for day in range(4):  # three days of history, then "today"
        clock["t"] = start + timedelta(days=day, hours=1)
        fake.seed_submission(clock["t"], f"try {day * 2 + 1}", score=base + day * 0.04)
        fake.seed_submission(clock["t"] + timedelta(hours=1), f"try {day * 2 + 2}", score=base + day * 0.04 + 0.01)
        fake.lb = [(t, 0.90 - i * 0.02 + day * 0.005) for i, t in enumerate(TEAMS)]
        fake.lb.insert(3 + max(0, 3 - day), ("You", base + day * 0.04 + 0.01))
        fake.lb.sort(key=lambda r: -(r[1] or 0))
        core.lb_snap(ctx)
    clock["t"] = start + timedelta(days=3, hours=2)
    fake.seed_submission(clock["t"], "latest pending try", status="pending", score=None)
    return ctx


DEMO_LOG = (
    '[{"stream_name":"stdout","time":4.1,"data":"loading data\\n"},'
    '{"stream_name":"stdout","time":1260.5,"data":"fold 5 AUC 0.861\\n"},'
    '{"stream_name":"stdout","time":1302.0,"data":"wrote submission.csv\\n"}]'
)


def demo_adapter() -> FakeAdapter:
    """The invented Kaggle behind a `demo = true` project (ck init --demo). Rebuilt each run; nothing is sent."""
    now = utcnow()
    fake = FakeAdapter(now=utcnow, max_daily=5)
    fake.sample_value = Sample(["id", "label"], 100)
    fake.metric = "AUC"
    fake.deadline = now + timedelta(days=20)
    fake.quota_value = Quota(7.5, 30.0, 0.0, 20.0, now + timedelta(days=4))
    for day in range(3, 0, -1):
        t = now - timedelta(days=day)
        fake.seed_submission(t, f"try {7 - 2 * day}", score=0.70 + (3 - day) * 0.04)
        fake.seed_submission(t + timedelta(hours=1), f"try {8 - 2 * day}", score=0.71 + (3 - day) * 0.04)
    fake.seed_submission(now - timedelta(minutes=20), "latest pending try", status="pending", score=None)
    fake.lb = sorted([(t, 0.90 - i * 0.02) for i, t in enumerate(TEAMS)] + [("You", 0.79)], key=lambda r: -r[1])
    fake.notebooks[("alice/demo-notebook", 1)] = NotebookRun("complete", "", ["submission.csv"])
    fake.add_run("alice/demo-notebook", 1, "complete", log=DEMO_LOG, files={"submission.csv": b"id,label\n1,0.5\n"})
    fake.add_run("alice/demo-notebook", 2, "running")
    fake.mine = [KernelInfo("alice/demo-notebook", "Demo notebook", 2, now - timedelta(minutes=30), "gpu")]
    return fake
