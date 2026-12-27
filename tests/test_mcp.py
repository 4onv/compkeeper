from compkeeper.mcp_server import build_tools


def test_tools_exist_and_submit_is_two_step(env):
    tools = build_tools(env.root, env.fake)
    assert {"status", "subs", "lb_snap", "lb_history", "check_submission", "fill_plan", "submit", "log"} <= set(tools)
    plan = tools["submit"](message="m", file=env.csv())
    assert plan["ok"] and plan["result"] == "dry_run" and env.fake.sent == []
    sent = tools["submit"](message="m", file=env.csv(), confirm=True, by="agent-1")
    assert sent["result"] == "sent" and len(env.fake.sent) == 1
    assert tools["log"]()["events"][0]["by"] == "agent-1"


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
