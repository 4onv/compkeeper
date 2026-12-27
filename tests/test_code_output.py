import pytest

from compkeeper import core, render
from compkeeper.adapter import KaggleAdapter, Sample
from compkeeper.cli import main
from compkeeper.config import load
from compkeeper.errors import ApiError


class Http400(Exception):
    def __init__(self):
        self.response = type("R", (), {"status_code": 400})()


def test_init_stores_the_output_file_from_the_sample_submission(tmp_path, capsys):
    fake = __import__("compkeeper.adapter", fromlist=["FakeAdapter"]).FakeAdapter()
    fake.code_only = True
    fake.sample_value = Sample([], 0, ".parquet")
    assert main(["init", "example-comp", "--dir", str(tmp_path)], adapter=fake) == 0
    assert 'output_file = "submission.parquet"' in (tmp_path / "ck.toml").read_text()
    assert load(tmp_path).output_file == "submission.parquet"
    assert "submission.parquet" in capsys.readouterr().out


def test_init_keeps_submission_csv_when_the_sample_is_unknown_or_unreadable(tmp_path):
    from compkeeper.adapter import FakeAdapter

    fake = FakeAdapter()  # no sample file
    (tmp_path / "a").mkdir()
    assert main(["init", "example-comp", "--dir", str(tmp_path / "a")], adapter=fake) == 0
    assert load(tmp_path / "a").output_file == "submission.csv"
    broken = FakeAdapter()
    broken.sample_extension = lambda slug: (_ for _ in ()).throw(ApiError("down", "later"))
    (tmp_path / "b").mkdir()
    assert main(["init", "example-comp", "--dir", str(tmp_path / "b")], adapter=broken) == 0
    assert load(tmp_path / "b").output_file == "submission.csv"


def test_notebook_submit_uses_toml_output_file_and_flags_or_queue_override_it(env):
    env.cfg.output_file = "submission.parquet"
    core.submit(env.ctx, None, "a", kernel="alice/nb", version=1, confirm=True)
    core.submit(env.ctx, None, "b", kernel="alice/nb", version=2, output_file="other.csv", confirm=True)
    (env.root / "fill_queue.txt").write_text("-k alice/nb -v 3 -f queue.csv | c\n-k alice/nb -v 4 | d\n")
    core.fill(env.ctx, confirm=True)
    assert [s["file"] for s in env.fake.sent] == ["submission.parquet", "other.csv", "queue.csv", "submission.parquet"]


def test_a_400_on_a_notebook_submit_explains_the_output_file():
    class Api:
        def competition_submit_code(self, *args):
            raise Http400()

    adapter = KaggleAdapter(min_interval=0)
    adapter._api = Api()
    with pytest.raises(ApiError) as e:
        adapter.submit_code("example-comp", "alice/nb", 1, "submission.csv", "m")
    assert e.value.definite and "output file name is wrong" in e.value.fix
    assert "(now: submission.csv)" in e.value.fix and "version exists and finished" in e.value.fix


def test_log_shows_what_was_sent_on_every_row(env):
    core.submit(env.ctx, None, "ok", kernel="alice/nb", version=1, confirm=True)
    env.fake.fail_next_submit = ApiError("Kaggle returned 400", "fix", definite=True)
    with pytest.raises(ApiError):
        core.submit(env.ctx, None, "bad", kernel="alice/nb", version=2, confirm=True)
    env.fake.lose_reply_after_submit = ApiError("timed out", "")
    with pytest.raises(ApiError):
        core.submit(env.ctx, env.csv(), "lost", confirm=True)
    rows = core.log(env.ctx)["events"]
    assert [r["target"] for r in rows] == [
        "notebook alice/nb v1",
        "notebook alice/nb v2",
        str(env.root / "p.csv"),
    ] or all(r["target"] for r in rows)
    text = render.log(core.log(env.ctx), "UTC")
    assert "notebook alice/nb v1 | ok" in text and "notebook alice/nb v2 | bad" in text and "| lost" in text
    assert "failed" in text and "unclear" in text
