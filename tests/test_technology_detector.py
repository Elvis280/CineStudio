"""Tests for deterministic parser-based technology detection."""

from backend.analysis.technology_detector import TechnologyDetector
from backend.models.repository import EvidenceClassification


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
