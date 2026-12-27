from pathlib import Path

from compkeeper.mcp_server import build_tools


def test_tools_exist_and_submit_is_two_step(env):
    tools = build_tools(env.root, env.fake)
    assert {"status", "subs", "lb_snap", "lb_history", "check_submission", "fill_plan", "submit", "log"} <= set(tools)
    plan = tools["submit"](message="m", file=env.csv())
    assert plan["ok"] and plan["result"] == "dry_run" and env.fake.sent == []
    sent = tools["submit"](message="m", file=env.csv(), confirm=True, by="agent-1")
    assert sent["result"] == "sent" and len(env.fake.sent) == 1
    assert tools["log"]()["events"][0]["by"] == "agent-1"


def test_mcp_cannot_submit_outside_the_project_or_credentials(env, tmp_path_factory):
    tools = build_tools(env.root, env.fake)
    outside = tmp_path_factory.mktemp("away") / "p.csv"
    outside.write_text("id,label\n1,0\n2,1\n3,0\n")
    for path in (str(outside), str(Path.home() / ".kaggle" / "kaggle.json")):
        out = tools["submit"](message="m", file=path, confirm=True)
        assert out["ok"] is False and env.fake.sent == []


def test_mcp_submit_accepts_output_file_and_validates_version(env):
    tools = build_tools(env.root, env.fake)
    out = tools["submit"](message="m", kernel="alice/nb", version=2, output_file="preds.csv", confirm=True)
    assert out["result"] == "sent" and env.fake.sent[0]["file"] == "preds.csv"
    assert tools["submit"](message="m2", kernel="alice/nb", version=0)["ok"] is False


def test_tool_errors_return_the_fix_instead_of_crashing(env):
    for _ in range(5):
        env.fake.seed_submission(env.clock["t"], "x")
    out = build_tools(env.root, env.fake)["submit"](message="m", file=env.csv(), confirm=True)
    assert out["ok"] is False and out["error"]["code"] == "limit" and out["error"]["fix"]


def test_mcp_cannot_submit_when_allow_submit_false(make_env):
    env = make_env(allow_submit=False)
    (env.root / "ck.toml").write_text(
        (env.root / "ck.toml").read_text().replace("allow_submit = true", "allow_submit = false")
    )
    out = build_tools(env.root, env.fake)["submit"](message="m", file=env.csv(), confirm=True)
    assert out["ok"] is False and "allow_submit" in out["error"]["fix"] and env.fake.sent == []


def test_mcp_submit_again_reruns_a_notebook_but_other_guards_still_apply(env):
    tools = build_tools(env.root, env.fake)
    args = {"message": "m", "kernel": "alice/nb", "version": 1, "confirm": True}
    assert tools["submit"](**args)["result"] == "sent"
    assert tools["submit"](**args)["result"] == "skipped"
    assert tools["submit"](**args, again=True)["result"] == "sent"
    for _ in range(5):
        env.fake.seed_submission(env.clock["t"], "x")
    assert tools["submit"](**args, again=True)["error"]["code"] == "limit"  # the limit still applies


def test_missing_ck_toml_returns_the_fix_instead_of_a_raw_tool_error(tmp_path):
    from compkeeper.adapter import FakeAdapter

    tools = build_tools(tmp_path, FakeAdapter())
    for name in ("status", "log", "fill_plan"):
        out = tools[name]()
        assert out["ok"] is False and out["error"]["code"] == "usage"
        assert "--dir" in out["error"]["fix"] and str(tmp_path) in out["error"]["fix"]


def test_broken_ck_toml_keeps_its_own_fix(tmp_path):
    from compkeeper.adapter import FakeAdapter

    (tmp_path / "ck.toml").write_text("competition = \n", encoding="utf-8")
    out = build_tools(tmp_path, FakeAdapter())["status"]()
    assert out["ok"] is False and "not valid TOML" in out["error"]["message"]
