# Copyright 2026 James Liebel
# Licensed under the Apache License, Version 2.0. See LICENSE.
"""The competition profile: what kind of competition this is and what its rules are.

Every competition sets its own rules: file or notebook submissions, higher or lower scores, how many final picks,
what the sample file looks like. ck reads them once (`ck init`, `ck profile --refresh`), keeps the raw facts in
.ck/state.db, and builds the profile from those facts plus the [profile] table in ck.toml every time it runs.

Each field also records where its value came from. The order is always:
    ck.toml [profile]  ->  Kaggle API  ->  competition page text  ->  leaderboard order  ->  default
Everything here is pure: no network, no files.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath

KINDS = ("file", "notebook", "simulation", "no_leaderboard")
DIRECTIONS = ("higher", "lower", "unknown")
SCORE_KINDS = ("score", "rating")
DEFAULT_FILE_TYPES = [".csv", ".gz", ".parquet", ".zip"]  # when the competition has no (clear) sample file
ANY_TYPE = "*"
BENCHMARK_SUFFIXES = (".csv", ".parquet", ".zip", ".gz", ".json", ".npz", ".tsv", ".txt")

# Settings people may put in the [profile] table of ck.toml, and what each must be.
OVERRIDES = {
    "kind": "one of " + ", ".join(KINDS),
    "direction": "higher, lower or unknown",
    "picks": "a whole number, 0 or more",
    "sample": "a file name from the competition's data, or a folder ending in /",
    "file_types": 'a list of file endings, e.g. [".csv", ".zip"], or ["*"] for any',
    "lifetime_cap": "a whole number, 1 or more",
    "score_kind": "score or rating",
}


@dataclass
class Profile:
    slug: str
    title: str = ""
    kind: str = "file"  # file | notebook | simulation | no_leaderboard
    daily_limit: int = 0  # Kaggle's max_daily_submissions; 0 = Kaggle did not say. Guards use live counts.
    lifetime_cap: int | None = None  # total submissions allowed, when the rules set one (ck.toml only)
    team_size: int | None = None
    final_deadline: str | None = None  # ISO UTC
    merger_deadline: str | None = None
    entry_deadline: str | None = None
    late_submissions: bool | None = None  # after the final deadline: does Kaggle still score? None = not closed yet
    metric: str = ""
    direction: str = "unknown"  # higher | lower | unknown
    picks: int = 2  # final submissions you may select; 0 = no final selection
    sample: str | None = None  # path of the sample file inside the data; a folder ends in "/"
    file_types: list[str] = field(default_factory=lambda: list(DEFAULT_FILE_TYPES))  # ["*"] = any
    output_file: str = "submission.csv"  # notebook competitions: the file the notebook must write
    inference_api: bool = False  # notebook competitions where Kaggle's API writes the file during the rerun
    runtime_limit_min: dict = field(default_factory=dict)  # e.g. {"cpu": 540, "gpu": 300}
    internet: bool | None = None  # False: the rules say internet must be off in the notebook
    gpu: bool | None = None  # False: the rules say GPU notebooks can't be submitted
    score_kind: str = "score"  # score | rating (simulations: ratings move after every game)
    source: dict = field(default_factory=dict)  # field -> ck.toml | api | page | leaderboard | default
    notes: list[str] = field(default_factory=list)
    detected_utc: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# small detectors, each testable on its own
# ---------------------------------------------------------------------------
LOWER_WORDS = ("error", "loss", "rmse", "rmsle", "mae", "mse", "deviance", "crps", "brier", "logloss", "distance")
HIGHER_WORDS = (
    "accuracy",
    "auc",
    "roc",
    "f1",
    "fscore",
    "f-score",
    "map",
    "precision",
    "recall",
    "r2",
    "rand",
    "kappa",
    "iou",
    "dice",
    "correlation",
    "spearman",
    "pearson",
    "ndcg",
)


def metric_direction(metric: str) -> str | None:
    """Guess the direction from a metric's name ('Log Loss' -> lower, 'Roc Auc Score' -> higher). None if unsure."""
    words = set(re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)?", (metric or "").lower()))
    lower = any(w in words for w in LOWER_WORDS)
    higher = any(w in words for w in HIGHER_WORDS)
    if lower == higher:  # neither, or both (a custom name): don't guess
        return None
    return "lower" if lower else "higher"


def board_direction(scores: list[float | None]) -> str | None:
    """Kaggle lists the best score first, so first vs last row tells the direction. None if tied or too short."""
    vals = [s for s in scores if s is not None]
    if len(vals) < 2 or vals[0] == vals[-1]:
        return None
    return "higher" if vals[0] > vals[-1] else "lower"


def page_direction(text: str) -> str | None:
    """An explicit sentence on the evaluation page: 'Lower is better.', 'the goal is to maximize ...'."""
    t = (text or "").lower()
    lower = re.search(r"\b(lower|smaller) (scores? )?(is|are) better\b|\b(goal|aim) is to minimi[sz]e\b", t)
    higher = re.search(r"\b(higher|larger|bigger) (scores? )?(is|are) better\b|\b(goal|aim) is to maximi[sz]e\b", t)
    if bool(lower) == bool(higher):
        return None
    return "lower" if lower else "higher"


_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "ten": 10}


def picks_from_text(text: str) -> int | None:
    """'You may select up to two (2) Final Submissions' -> 2; 'select one (1) Final Submission' -> 1."""
    t = text or ""
    m = re.search(r"select\s+(?:up\s+to\s+)?(?:[a-z]+\s+)?\(?(\d+)\)?\s+final\s+submission", t, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"select\s+(?:up\s+to\s+)?(one|two|three|four|five|six|ten)\s+final\s+submission", t, re.I)
    return _NUMBER_WORDS[m.group(1).lower()] if m else None


def output_file_from_text(text: str) -> tuple[str | None, bool]:
    """(file name, inference_api) from a Code Requirements page."""
    t = text or ""
    m = re.search(r"must be named\s+`?([A-Za-z0-9_\-]+\.[A-Za-z0-9]+)", t, re.I)
    if m:
        return m.group(1), False
    if re.search(r"must be generated by the API", t, re.I):
        return None, True
    return None, False


def notebook_rules_from_text(text: str) -> dict:
    """Run-time limits, internet and GPU rules from a Code Requirements page."""
    out: dict = {"runtime_limit_min": {}, "internet": None, "gpu": None}
    for kind, amount, unit in re.findall(
        r"\b(CPU|GPU|TPU) Notebook <= ?(\d+) ?(minutes?|hours?) run-?time", text, re.I
    ):
        minutes = int(amount) * (60 if unit.lower().startswith("hour") else 1)
        out["runtime_limit_min"][kind.lower()] = minutes
    if re.search(r"internet access (is )?disabled", text, re.I):
        out["internet"] = False
    if re.search(r"GPU Notebook submissions are disabled", text, re.I):
        out["gpu"] = False
    return out


def looks_like_simulation(text: str) -> bool:
    """Evaluation pages of game competitions talk about episodes and a skill rating."""
    t = (text or "").lower()
    return "skill rating" in t and "episode" in t


def _is_sample_name(name: str) -> bool:
    flat = re.sub(r"[^a-z]", "", name.lower())
    stem = PurePosixPath(name.lower()).stem
    return ("sample" in flat and "submission" in flat) or stem in ("gender_submission", "submission_format")


def sample_candidates(names: list[str]) -> list[str]:
    """Sample files and sample folders (ending in /) among the competition's data file names."""
    folders: list[str] = []
    files: list[str] = []
    for name in names:
        parts = name.strip("/").split("/")
        folder = next((i for i, p in enumerate(parts[:-1]) if _is_sample_name(p)), None)
        if folder is not None:  # inside a sample folder: the folder is the sample
            path = "/".join(parts[: folder + 1]) + "/"
            if path not in folders:
                folders.append(path)
        elif _is_sample_name(parts[-1]):
            files.append(name)
    return files + folders


def choose_sample(candidates: list[str]) -> tuple[str | None, str | None]:
    """(sample, note). One clear sample wins; several equally good ones need a choice in ck.toml."""
    files = [c for c in candidates if not c.endswith("/")]
    folders = [c for c in candidates if c.endswith("/")]
    if len(files) == 1:
        return files[0], None
    top = [f for f in files if "/" not in f]
    if len(top) == 1:
        return top[0], None
    if files:
        return None, (
            f"This competition has several sample files ({', '.join(files[:4])}). ck compares columns and rows only "
            f'when it knows which one applies: add sample = "{files[0]}" (or another) to [profile] in ck.toml.'
        )
    if folders:
        return min(folders, key=len), None
    return None, None


def file_types_for(sample: str | None, candidates: list[str]) -> list[str]:
    """Which file endings ck accepts for upload."""
    if sample and sample.endswith("/"):
        return [ANY_TYPE]  # a folder of agent code or binaries: Kaggle takes an archive or a single file
    names = [sample] if sample else [c for c in candidates if not c.endswith("/")]
    if not names:
        return list(DEFAULT_FILE_TYPES)
    types: set[str] = set()
    for n in names:
        ext = PurePosixPath(n.lower()).suffix
        types.add(ext)
        if ext == ".csv":
            types.update({".zip", ".gz"})  # big CSVs are often zipped or gzipped
    return sorted(types)


def type_ok(name: str, types: list[str]) -> bool:
    return ANY_TYPE in types or any(name.lower().endswith(t.lower()) for t in types)


def is_benchmark(team_name: str) -> bool:
    """Host benchmark rows on the leaderboard carry a file name instead of a team name (e.g. 'reference.csv')."""
    return (team_name or "").strip().lower().endswith(BENCHMARK_SUFFIXES)


# ---------------------------------------------------------------------------
# facts -> profile
# ---------------------------------------------------------------------------
def facts_from(info: dict, files: list[str] | None, pages: dict[str, str] | None, board: list | None) -> dict:
    """Keep only what the profile needs from Kaggle's answers. This is what .ck/state.db caches."""
    pages = pages or {}
    evaluation = " ".join(t for n, t in pages.items() if "evaluation" in n.lower())
    rules = " ".join(t for n, t in pages.items() if "rule" in n.lower()) or " ".join(pages.values())
    code = " ".join(t for n, t in pages.items() if "code" in n.lower() and "requirement" in n.lower())
    out_file, api = output_file_from_text(code)
    return {
        "info": info,
        "samples": sample_candidates(files) if files is not None else None,
        "n_files": len(files) if files is not None else None,
        "page": {
            "found": bool(pages),
            "picks": picks_from_text(rules),
            "direction": page_direction(evaluation),
            "simulation": looks_like_simulation(evaluation + " " + rules),
            "output_file": out_file,
            "inference_api": api,
            **notebook_rules_from_text(code),
        },
        "board": None if board is None else [s for name, s in board if not is_benchmark(name)][:100],
        "board_benchmarks": None if board is None else sum(1 for name, _ in board if is_benchmark(name)),
    }


def build(slug: str, facts: dict, overrides: dict | None = None, now_iso: str = "") -> Profile:
    """The profile from cached facts plus the [profile] table of ck.toml. Never fails: unknowns get defaults."""
    o = overrides or {}
    info = facts.get("info") or {}
    page = facts.get("page") or {}
    board = facts.get("board")
    p = Profile(slug=slug, title=info.get("title") or slug, detected_utc=facts.get("taken_utc"))
    src = p.source

    def pick(name, *options, default):
        """First non-None of (ck.toml, then each (value, source) option), else the default."""
        if name in o:
            src[name] = "ck.toml"
            return o[name]
        for value, where in options:
            if value is not None:
                src[name] = where
                return value
        src[name] = "default"
        return default

    metric = info.get("metric") or ""
    p.metric, src["metric"] = metric, "api" if info else "default"
    board_empty = board is not None and len(board) == 0
    kind_api = None
    if info.get("code_only"):
        kind_api = "notebook"
    elif "simulations" in [t.lower() for t in info.get("tags") or []]:
        kind_api = "simulation"
    elif info and not metric and board_empty:
        kind_api = "no_leaderboard"
    p.kind = pick(
        "kind",
        (kind_api, "api"),
        ("simulation" if page.get("simulation") else None, "page"),  # game competitions without the tag
        ("file" if info else None, "api"),
        default="file",
    )

    p.daily_limit = int(info.get("max_daily") or 0)
    src["daily_limit"] = "api" if p.daily_limit else "default"
    p.lifetime_cap = pick("lifetime_cap", default=None)
    p.team_size = info.get("team_size") or None
    src["team_size"] = "api" if p.team_size else "default"
    for name, key in (
        ("final_deadline", "deadline"),
        ("merger_deadline", "merger_deadline"),
        ("entry_deadline", "entry_deadline"),
    ):
        setattr(p, name, info.get(key))
        src[name] = "api" if info.get(key) else "default"
    closed = bool(info.get("deadline") and now_iso and info["deadline"] < now_iso)
    if closed:  # Kaggle keeps scoring (off the leaderboard) unless it turned submissions off
        p.late_submissions = not info.get("submissions_disabled", False)
    elif info.get("submissions_disabled"):
        p.late_submissions = False
    src["late_submissions"] = "api" if p.late_submissions is not None else "default"

    p.score_kind = pick("score_kind", ("rating" if p.kind == "simulation" else None, "api"), default="score")
    by_board = board_direction(board or [])
    p.direction = pick(
        "direction",
        (metric_direction(metric), "api"),
        (page.get("direction"), "page"),
        (by_board, "leaderboard"),
        ("higher" if p.score_kind == "rating" else None, "default"),
        default="unknown",
    )
    if src["direction"] in ("api", "page") and by_board and by_board != p.direction:
        p.notes.append(
            f"The metric name or page suggested {p.direction} is better, but the leaderboard is sorted the other way, "
            f'so ck uses {by_board}. If that is wrong, set direction = "{p.direction}" in [profile].'
        )
        p.direction, src["direction"] = by_board, "leaderboard"
    if p.direction == "unknown" and p.kind != "no_leaderboard":
        p.notes.append(
            'ck could not tell whether higher or lower scores are better. Add direction = "higher" (or "lower") '
            "to [profile] in ck.toml so ranks, gaps and best scores read the right way."
        )

    no_board = p.kind == "no_leaderboard"
    p.picks = pick("picks", (0 if no_board else None, "api"), (page.get("picks"), "page"), default=2)

    samples = facts.get("samples")
    detected, sample_note = choose_sample(samples or [])
    p.sample = pick("sample", (detected, "api"), default=None)
    if sample_note and "sample" not in o:
        p.notes.append(sample_note)
    if samples is not None and not samples and p.kind in ("file", "simulation"):
        p.notes.append("This competition has no sample submission file, so ck checks only the file type and size.")
    p.file_types = pick(
        "file_types",
        (file_types_for(p.sample, samples or []) if samples is not None else None, "api"),
        default=list(DEFAULT_FILE_TYPES),
    )

    sample_ext = PurePosixPath(p.sample).suffix if p.sample and not p.sample.endswith("/") else ""
    p.inference_api = bool(page.get("inference_api"))
    from_page = page.get("output_file") or ("submission.parquet" if p.inference_api else None)
    p.output_file = from_page or (f"submission{sample_ext}" if sample_ext else "submission.csv")
    src["output_file"] = "page" if from_page else ("api" if sample_ext else "default")
    p.runtime_limit_min = page.get("runtime_limit_min") or {}
    p.internet = page.get("internet")
    p.gpu = page.get("gpu")
    for name in ("inference_api", "runtime_limit_min", "internet", "gpu"):
        src[name] = "page" if page.get("found") else "default"
    if not info:
        p.notes.append("Kaggle's competition details were not available; most fields are defaults.")
    p.notes += facts.get("problems") or []
    return p


def check_overrides(table: object) -> dict:
    """Validate the [profile] table of ck.toml. Returns the clean dict or raises ValueError with what is wrong."""
    if not isinstance(table, dict):
        raise ValueError("[profile] in ck.toml must be a table.")
    out = {}
    for key, value in table.items():
        if key not in OVERRIDES:
            raise ValueError(f"[profile] has an unknown setting '{key}'. Allowed: {', '.join(OVERRIDES)}.")
        ok = {
            "kind": value in KINDS,
            "direction": value in DIRECTIONS,
            "picks": isinstance(value, int) and not isinstance(value, bool) and value >= 0,
            "sample": isinstance(value, str) and bool(value.strip()),
            "file_types": isinstance(value, list)
            and bool(value)
            and all(isinstance(t, str) and (t == ANY_TYPE or t.startswith(".")) for t in value),
            "lifetime_cap": isinstance(value, int) and not isinstance(value, bool) and value >= 1,
            "score_kind": value in SCORE_KINDS,
        }[key]
        if not ok:
            raise ValueError(f"[profile] {key} must be {OVERRIDES[key]}, not {value!r}.")
        out[key] = [t.lower() for t in value] if key == "file_types" else value
    return out
