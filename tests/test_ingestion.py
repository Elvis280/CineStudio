"""Repository URL validation, file filtering, and technology detection."""

from backend.ingestion.url_parser import InvalidGitHubURLError, parse_github_url
from backend.ingestion.file_filter import DownloadBudget, classify_and_filter_entry
from backend.analysis.technology_detector import TechnologyDetector
from backend.models.repository import EvidenceClassification


VALID_URLS = [('https://github.com/pallets/flask', 'pallets', 'flask', 'https://github.com/pallets/flask'),
 ('https://github.com/pallets/flask/', 'pallets', 'flask', 'https://github.com/pallets/flask'),
 ('https://github.com/pallets/flask.git', 'pallets', 'flask', 'https://github.com/pallets/flask'),
 ('https://github.com/pallets/flask.git/', 'pallets', 'flask', 'https://github.com/pallets/flask'),
 ('http://github.com/tiangolo/fastapi', 'tiangolo', 'fastapi', 'https://github.com/tiangolo/fastapi'),
 ('https://www.github.com/openai/openai-python',
  'openai',
  'openai-python',
  'https://github.com/openai/openai-python'),
 ('  https://github.com/my-org/my.repo_1  ',
  'my-org',
  'my.repo_1',
  'https://github.com/my-org/my.repo_1')]


INVALID_URLS = ['',
 '   ',
 'not-a-url',
 'ftp://github.com/pallets/flask',
 'https://gitlab.com/pallets/flask',
 'https://github.com.evil.com/pallets/flask',
 'https://user:pass@github.com/pallets/flask',
 'https://github.com:443/pallets/flask',
 'https://github.com/pallets',
 'https://github.com/pallets/flask/issues',
 'https://github.com/pallets/flask/tree/main/src',
 'https://github.com/pallets/flask/blob/main/README.md',
 'https://github.com/pallets/flask?tab=readme',
 'https://github.com/pallets/flask#readme',
 'https://github.com/issues/123',
 'https://github.com/pallets/..',
 'https://github.com/pallets/flask with spaces',
 'javascript:alert(1)']


def test_repository_url_normalization():
    actual=[]
    for url,owner,repo,canonical in VALID_URLS:
        value=parse_github_url(url)
        actual.append((value.owner,value.repo,value.canonical_url,value.full_name))
    expected=[(owner,repo,canonical,f"{owner}/{repo}") for _,owner,repo,canonical in VALID_URLS]
    assert actual==expected


def _assert_rejected(urls):
    accepted=[]
    for url in urls:
        try: parse_github_url(url)
        except InvalidGitHubURLError: continue
        accepted.append(url)
    assert not accepted, f"Unexpectedly accepted: {accepted}"


def test_bad_scheme_host_and_credentials_rejected():
    _assert_rejected(INVALID_URLS[:8]+INVALID_URLS[-1:])


def test_non_repository_and_ambiguous_paths_rejected():
    _assert_rejected(INVALID_URLS[8:-1])


EXCLUDED_PATHS = ['node_modules/react/index.js',
 '.git/HEAD',
 '.venv/Lib/site-packages/foo.py',
 'venv/bin/python',
 'dist/app.js',
 'build/output.js',
 '__pycache__/main.cpython-314.pyc',
 'assets/logo.png',
 'static/bundle.min.js',
 'static/styles.min.css',
 'static/app.js.map',
 'package-lock.json',
 'yarn.lock',
 'poetry.lock',
 'Cargo.lock',
 'models/weights.safetensors',
 'models/checkpoint.pt',
 'data/train.parquet',
 'proto/service_pb2.py']


def _assert_excluded(paths):
    failures=[]
    for path in paths:
        entry=classify_and_filter_entry(path=path,size=1024,sha="abc123")
        if entry.included or not entry.exclusion_reason: failures.append((path,entry.exclusion_reason))
    assert not failures, f"Unexpectedly included or unexplained: {failures}"


def test_vendor_build_and_cache_paths_excluded():
    _assert_excluded(EXCLUDED_PATHS[:7])


def test_generated_and_binary_artifacts_excluded():
    _assert_excluded(EXCLUDED_PATHS[7:])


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


def _index_by_name(technologies):
    return {t.name: t for t in technologies}


def test_detect_python_package_json_docker_and_confirmed_usage() -> None:
    detector = TechnologyDetector()
    manifests = {
        "requirements.txt": "fastapi>=0.115.0\nuvicorn[standard]==0.30.0\nredis>=5.0\n",
        "pyproject.toml": """
[project]
name = "demo"
requires-python = ">=3.11"
dependencies = ["sqlalchemy>=2.0", "pydantic>=2.7"]

[build-system]
requires = ["hatchling"]
""",
        "package.json": """
{
  "name": "demo-ui",
  "engines": {"node": ">=20"},
  "dependencies": {
    "react": "^19.0.0",
    "next": "15.1.0"
  },
  "devDependencies": {
    "typescript": "^5.7.0",
    "vite": "^6.0.0"
  }
}
""",
        "Dockerfile": "FROM python:3.12-slim\nWORKDIR /app\n",
        "docker-compose.yml": """
version: "3.9"
services:
  db:
    image: postgres:16-alpine
  cache:
    image: redis:7
""",
    }
    sources = {
        "backend/main.py": "from fastapi import FastAPI\nimport pydantic\n",
        "frontend/App.tsx": "import React from 'react';\n",
    }
    languages = {"Python": 40_000, "TypeScript": 20_000}

    results = detector.detect(
        manifest_contents=manifests,
        languages=languages,
        source_contents=sources,
    )
    by_name = _index_by_name(results)

    assert "FastAPI" in by_name
    assert by_name["FastAPI"].evidence_classification == EvidenceClassification.CONFIRMED_USAGE
    assert "backend/main.py" in by_name["FastAPI"].evidence

    assert "SQLAlchemy" in by_name
    assert by_name["SQLAlchemy"].evidence_classification == EvidenceClassification.DECLARED_DEPENDENCY

    assert "React" in by_name
    assert by_name["React"].evidence_classification == EvidenceClassification.CONFIRMED_USAGE

    assert "Next.js" in by_name
    assert by_name["Next.js"].evidence_classification == EvidenceClassification.DECLARED_DEPENDENCY
    assert by_name["Next.js"].version == "15.1.0"

    assert "Docker" in by_name
    assert "Docker Compose" in by_name
    assert "PostgreSQL" in by_name
    assert "Redis" in by_name
    assert "TypeScript" in by_name
    assert "Hatchling" in by_name


def test_detect_cargo_go_mod_and_pom_xml() -> None:
    detector = TechnologyDetector()
    manifests = {
        "Cargo.toml": """
[package]
name = "engine"
edition = "2021"

[dependencies]
axum = "0.7"
tokio = { version = "1.40", features = ["full"] }
""",
        "go.mod": """
module example.com/service

go 1.23

require (
    github.com/gin-gonic/gin v1.10.0
    gorm.io/gorm v1.25.10
)
""",
        "pom.xml": """
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <properties>
    <java.version>21</java.version>
  </properties>
  <dependencies>
    <dependency>
      <groupId>org.springframework.boot</groupId>
      <artifactId>spring-boot-starter-web</artifactId>
      <version>3.3.0</version>
    </dependency>
    <dependency>
      <groupId>org.postgresql</groupId>
      <artifactId>postgresql</artifactId>
    </dependency>
  </dependencies>
</project>
""",
    }
    sources = {
        "src/main.rs": "use axum::Router;\n",
        "main.go": 'package main\nimport "github.com/gin-gonic/gin"\n',
    }

    results = detector.detect(manifest_contents=manifests, source_contents=sources)
    by_name = _index_by_name(results)

    assert by_name["Axum"].evidence_classification == EvidenceClassification.CONFIRMED_USAGE
    assert by_name["Tokio"].evidence_classification == EvidenceClassification.DECLARED_DEPENDENCY
    assert by_name["Cargo"].category == "build_tool"

    assert by_name["Go"].version == "1.23"
    assert by_name["Gin"].evidence_classification == EvidenceClassification.CONFIRMED_USAGE
    assert by_name["GORM"].evidence_classification == EvidenceClassification.DECLARED_DEPENDENCY

    assert by_name["Maven"].category == "build_tool"
    assert by_name["Java"].version == "21"
    assert by_name["Spring Boot Web"].version == "3.3.0"
    assert by_name["PostgreSQL"].category == "database"
