"""Checks that back the promises in SAFETY.md."""

from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "compkeeper"


def test_only_the_adapter_imports_kaggle():
    for path in SRC.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        imports_kaggle = "import kaggle" in text or "from kaggle" in text
        assert imports_kaggle == (path.name == "adapter.py"), path.name


def test_ck_never_reads_credentials_or_environment_secrets():
    for path in SRC.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "/.kaggle" not in text and "\\.kaggle" not in text and "kaggle.json" not in text, path.name
        for call in ("os.environ", "getenv"):
            if call in text:
                assert path.name == "cli.py" and text.count("CK_BY") == 2, f"{path.name} reads the environment"


def test_no_network_libraries_outside_the_adapter():
    for path in SRC.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        for lib in ("import requests", "import urllib", "import http", "import socket", "import httpx"):
            assert lib not in text, f"{path.name} uses {lib}"
