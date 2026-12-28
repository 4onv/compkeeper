"""The Claude Code plugins and the skill stay in step with the package."""

import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "compkeeper" / "SKILL.md"


def version():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def without_mcp(text: str) -> str:
    """The skill-only plugin declares no MCP server, so the directory refuses text that tells Claude to run one."""
    for a, b in (
        (" through the `ck` (compkeeper) command or its MCP tools.", " through the `ck` (compkeeper) command."),
        ("`ck watch --state --json` (MCP: `get_monitor_state`). It answers", "`ck watch --state --json`. It answers"),
        ("use `--again` / `again=true`.", "use `--again`."),
    ):
        assert text.count(a) == 1, a
        text = text.replace(a, b)
    return re.sub(r"## MCP tools \(`ck mcp`\)\n.*?\n(?=## )", "", text, flags=re.S)


def test_every_skill_copy_is_the_same():
    text = SKILL.read_text(encoding="utf-8")
    full = ROOT / "plugins" / "compkeeper" / "skills" / "compkeeper" / "SKILL.md"
    assert full.read_text(encoding="utf-8") == text
    skill_only_path = ROOT / "plugins" / "compkeeper-skill" / "skills" / "compkeeper" / "SKILL.md"
    skill_only = skill_only_path.read_text(encoding="utf-8")
    assert skill_only == without_mcp(text)
    assert "mcp" not in skill_only.lower()


def test_skill_description_triggers_on_kaggle_work_and_links_are_absolute():
    text = SKILL.read_text(encoding="utf-8")
    front = text.split("---")[1]
    description = " ".join(front.split("description:", 1)[1].split())
    # a plain quoted string: some directory importers show a folded ">" literally
    assert description.startswith('"Kaggle competition') and len(description) < 1536
    for words in ("kaggle competitions submit", "429", "GPU or TPU quota", "leaderboard history", "final submissions"):
        assert words in description
    assert not re.search(r"\]\((?!https?://)", text), "relative links break in a copied plugin"


def test_manifests_match_the_package_version_and_the_skill_bundle_has_no_server():
    v = version()
    full = json.loads((ROOT / "plugins/compkeeper/.claude-plugin/plugin.json").read_text(encoding="utf-8"))
    skill = json.loads((ROOT / "plugins/compkeeper-skill/.claude-plugin/plugin.json").read_text(encoding="utf-8"))
    assert full["version"] == skill["version"] == v
    assert full["mcpServers"]["compkeeper"]["args"] == ["--from", f"compkeeper=={v}", "ck", "mcp"]
    assert "mcpServers" not in skill and "hooks" not in skill
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    assert [p["name"] for p in market["plugins"]] == ["compkeeper", "compkeeper-skill"]
    for p in market["plugins"]:
        assert (ROOT / p["source"] / ".claude-plugin" / "plugin.json").is_file()
    server = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    assert server["version"] == v and all(pkg["version"] == v for pkg in server["packages"])
