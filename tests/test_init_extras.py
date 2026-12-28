"""ck init --demo (practice without joining anything) and the AGENTS.md note."""

import json

from compkeeper.cli import AGENTS_START, main


def test_demo_folder_answers_every_read_command_without_kaggle(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("CK_OFFLINE", "1")  # proves nothing reaches Kaggle: a real call would fail
    assert main(["--dir", str(tmp_path), "init", "--demo", "--no-agents"]) == 0
    assert "Practice folder ready" in capsys.readouterr().out
    assert (tmp_path / "ck.toml").read_text(encoding="utf-8").startswith("demo = true")
    for argv in (["status"], ["recap"], ["kernels"], ["quota"], ["watch", "--state"], ["lb", "history"], ["profile"]):
        assert main(["--dir", str(tmp_path), "--json", *argv]) == 0, argv
        assert json.loads(capsys.readouterr().out)["ok"]
    assert main(["--dir", str(tmp_path), "--json", "submit", "-k", "alice/demo-notebook", "-v", "1", "-m", "t"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["check"]["ok"] and plan["slots_left_after"] >= 0


def test_agents_note_created_once_and_never_forced_into_an_existing_file(tmp_path, capsys):
    assert main(["--dir", str(tmp_path), "--json", "init", "--demo", "--agents"]) == 0
    assert json.loads(capsys.readouterr().out)["agents_note"] == "created"
    text = (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert "ck submit" in text and "kaggle competitions submit" in text and len(text.splitlines()) < 15
    assert main(["--dir", str(tmp_path), "--json", "init", "--demo", "--agents", "--force"]) == 0
    assert json.loads(capsys.readouterr().out)["agents_note"] == "already there"

    other = tmp_path / "other"
    other.mkdir()
    (other / "AGENTS.md").write_text("# Our rules\n", encoding="utf-8")
    assert main(["--dir", str(other), "--json", "init", "--demo", "--agents"]) == 0
    assert "ck init --agents --yes" in json.loads(capsys.readouterr().out)["agents_note"]
    assert (other / "AGENTS.md").read_text(encoding="utf-8") == "# Our rules\n"
    assert main(["--dir", str(other), "--json", "init", "--demo", "--agents", "--yes", "--force"]) == 0
    kept = (other / "AGENTS.md").read_text(encoding="utf-8")
    assert kept.startswith("# Our rules\n") and AGENTS_START in kept


def test_init_does_not_ask_when_not_interactive(env, tmp_path, capsys):
    folder = tmp_path / "real"
    folder.mkdir()
    assert main(["--dir", str(folder), "init", "example-comp"], adapter=env.fake) == 0
    assert not (folder / "AGENTS.md").exists()
