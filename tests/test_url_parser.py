"""Tests for GitHub URL validation and normalization."""

import pytest

from backend.ingestion.url_parser import InvalidGitHubURLError, parse_github_url


@pytest.mark.parametrize(
    ("raw_url", "expected_owner", "expected_repo", "expected_canonical"),
    [
        ("https://github.com/pallets/flask", "pallets", "flask", "https://github.com/pallets/flask"),
        ("https://github.com/pallets/flask/", "pallets", "flask", "https://github.com/pallets/flask"),
        ("https://github.com/pallets/flask.git", "pallets", "flask", "https://github.com/pallets/flask"),
        ("https://github.com/pallets/flask.git/", "pallets", "flask", "https://github.com/pallets/flask"),
        ("http://github.com/tiangolo/fastapi", "tiangolo", "fastapi", "https://github.com/tiangolo/fastapi"),
        ("https://www.github.com/openai/openai-python", "openai", "openai-python", "https://github.com/openai/openai-python"),
        ("  https://github.com/my-org/my.repo_1  ", "my-org", "my.repo_1", "https://github.com/my-org/my.repo_1"),
    ],
)
def test_valid_github_urls(raw_url: str, expected_owner: str, expected_repo: str, expected_canonical: str) -> None:
    identity = parse_github_url(raw_url)
    assert identity.owner == expected_owner
    assert identity.repo == expected_repo
    assert identity.canonical_url == expected_canonical
    assert identity.full_name == f"{expected_owner}/{expected_repo}"


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "not-a-url",
        "ftp://github.com/pallets/flask",
        "https://gitlab.com/pallets/flask",
        "https://github.com.evil.com/pallets/flask",
        "https://user:pass@github.com/pallets/flask",
        "https://github.com:443/pallets/flask",
        "https://github.com/pallets",
        "https://github.com/pallets/flask/issues",
        "https://github.com/pallets/flask/tree/main/src",
        "https://github.com/pallets/flask/blob/main/README.md",
        "https://github.com/pallets/flask?tab=readme",
        "https://github.com/pallets/flask#readme",
        "https://github.com/issues/123",
        "https://github.com/pallets/..",
        "https://github.com/pallets/flask with spaces",
        "javascript:alert(1)",
    ],
)
def test_invalid_github_urls(bad_url: str) -> None:
    with pytest.raises(InvalidGitHubURLError):
        parse_github_url(bad_url)
