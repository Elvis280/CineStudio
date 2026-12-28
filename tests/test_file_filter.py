"""Tests for repository file filtering, classification, and download budgets."""

import pytest

from backend.ingestion.file_filter import DownloadBudget, classify_and_filter_entry


@pytest.mark.parametrize(
    "excluded_path",
    [
        "node_modules/react/index.js",
        ".git/HEAD",
        ".venv/Lib/site-packages/foo.py",
        "venv/bin/python",
        "dist/app.js",
        "build/output.js",
        "__pycache__/main.cpython-314.pyc",
        "assets/logo.png",
        "static/bundle.min.js",
        "static/styles.min.css",
        "static/app.js.map",
        "package-lock.json",
        "yarn.lock",
        "poetry.lock",
        "Cargo.lock",
        "models/weights.safetensors",
        "models/checkpoint.pt",
        "data/train.parquet",
        "proto/service_pb2.py",
    ],
)
def test_excluded_files(excluded_path: str) -> None:
    entry = classify_and_filter_entry(path=excluded_path, size=1024, sha="abc123")
    assert entry.included is False
    assert entry.exclusion_reason is not None


def test_included_manifest_config_readme_and_entrypoint() -> None:
    manifest = classify_and_filter_entry(path="pyproject.toml", size=1200, sha="a")
    assert manifest.included is True
    assert manifest.is_manifest is True

    dockerfile = classify_and_filter_entry(path="Dockerfile", size=500, sha="b")
    assert dockerfile.included is True
    assert dockerfile.is_config is True

    readme = classify_and_filter_entry(path="README.md", size=4000, sha="c")
    assert readme.included is True
    assert readme.is_readme is True

    entrypoint = classify_and_filter_entry(path="src/main.py", size=2000, sha="d")
    assert entrypoint.included is True
    assert entrypoint.is_entrypoint is True

    source = classify_and_filter_entry(path="src/utils/helpers.py", size=1500, sha="e")
    assert source.included is True
    assert source.is_manifest is False
    assert source.is_entrypoint is False


def test_oversized_source_file_excluded_but_manifest_retained() -> None:
    big_source = classify_and_filter_entry(
        path="src/huge.py",
        size=500_000,
        sha="big1",
        max_file_size_bytes=262_144,
    )
    assert big_source.included is False
    assert big_source.exclusion_reason == "exceeds_max_file_size"

    big_readme = classify_and_filter_entry(
        path="README.md",
        size=500_000,
        sha="big2",
        max_file_size_bytes=262_144,
    )
    assert big_readme.included is True


def test_download_budget_enforcement() -> None:
    budget = DownloadBudget(max_file_size_bytes=100, max_total_download_bytes=150)
    assert budget.can_download(80) is True
    assert budget.reserve(80) is True
    assert budget.files_downloaded == 1
    assert budget.bytes_used == 80

    assert budget.can_download(101) is False
    assert budget.reserve(101) is False

    assert budget.can_download(80) is False
    assert budget.reserve(60) is True
    assert budget.bytes_used == 140
    assert budget.files_downloaded == 2
