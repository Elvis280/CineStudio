"""Deterministic, parser-based technology detector without LLM calls."""

from __future__ import annotations

import ast
import json
import re
import tomllib
import xml.etree.ElementTree as ET
from pathlib import PurePosixPath
from typing import Any

import yaml

from backend.models.repository import EvidenceClassification, Technology, TechnologyContext

# Mapping of normalized package identifier -> (Display Name, Category)
_PYTHON_PACKAGES: dict[str, tuple[str, str]] = {
    "fastapi": ("FastAPI", "framework"),
    "flask": ("Flask", "framework"),
    "django": ("Django", "framework"),
    "starlette": ("Starlette", "framework"),
    "tornado": ("Tornado", "framework"),
    "aiohttp": ("aiohttp", "framework"),
    "streamlit": ("Streamlit", "framework"),
    "gradio": ("Gradio", "framework"),
    "celery": ("Celery", "infrastructure"),
    "sqlalchemy": ("SQLAlchemy", "database"),
    "sqlmodel": ("SQLModel", "database"),
    "psycopg": ("PostgreSQL (psycopg)", "database"),
    "psycopg2": ("PostgreSQL (psycopg2)", "database"),
    "psycopg2-binary": ("PostgreSQL (psycopg2)", "database"),
    "asyncpg": ("PostgreSQL (asyncpg)", "database"),
    "pymongo": ("MongoDB", "database"),
    "motor": ("MongoDB (motor)", "database"),
    "redis": ("Redis", "database"),
    "elasticsearch": ("Elasticsearch", "database"),
    "chromadb": ("ChromaDB", "database"),
    "qdrant-client": ("Qdrant", "database"),
    "pydantic": ("Pydantic", "library"),
    "httpx": ("HTTPX", "library"),
    "requests": ("Requests", "library"),
    "uvicorn": ("Uvicorn", "server"),
    "gunicorn": ("Gunicorn", "server"),
    "pytest": ("pytest", "testing"),
    "unittest": ("unittest", "testing"),
    "playwright": ("Playwright", "testing"),
    "torch": ("PyTorch", "ml_framework"),
    "tensorflow": ("TensorFlow", "ml_framework"),
    "scikit-learn": ("scikit-learn", "ml_framework"),
    "numpy": ("NumPy", "library"),
    "pandas": ("Pandas", "library"),
    "transformers": ("Hugging Face Transformers", "ml_framework"),
    "langchain": ("LangChain", "framework"),
    "networkx": ("NetworkX", "library"),
    "typer": ("Typer", "library"),
    "click": ("Click", "library"),
    "jinja2": ("Jinja2", "library"),
    "werkzeug": ("Werkzeug", "library"),
    "alembic": ("Alembic", "database"),
    "docker": ("Docker SDK", "infrastructure"),
    "boto3": ("AWS SDK (boto3)", "infrastructure"),
    "ruff": ("Ruff", "build_tool"),
    "mypy": ("mypy", "build_tool"),
    "black": ("Black", "build_tool"),
    "poetry": ("Poetry", "build_tool"),
    "hatchling": ("Hatchling", "build_tool"),
    "flit-core": ("Flit", "build_tool"),
    "setuptools": ("setuptools", "build_tool"),
    "maturin": ("Maturin", "build_tool"),
}

_PYTHON_IMPORT_ALIASES: dict[str, str] = {
    "psycopg2": "psycopg2",
    "sklearn": "scikit-learn",
    "bs4": "beautifulsoup4",
    "yaml": "pyyaml",
    "pil": "pillow",
    "cv2": "opencv-python",
}

_JS_PACKAGES: dict[str, tuple[str, str]] = {
    "react": ("React", "framework"),
    "react-dom": ("React DOM", "framework"),
    "next": ("Next.js", "framework"),
    "vue": ("Vue.js", "framework"),
    "nuxt": ("Nuxt", "framework"),
    "svelte": ("Svelte", "framework"),
    "@sveltejs/kit": ("SvelteKit", "framework"),
    "@angular/core": ("Angular", "framework"),
    "astro": ("Astro", "framework"),
    "express": ("Express", "framework"),
    "fastify": ("Fastify", "framework"),
    "koa": ("Koa", "framework"),
    "@nestjs/core": ("NestJS", "framework"),
    "hono": ("Hono", "framework"),
    "electron": ("Electron", "framework"),
    "tailwindcss": ("Tailwind CSS", "library"),
    "gsap": ("GSAP", "library"),
    "d3": ("D3.js", "library"),
    "three": ("Three.js", "library"),
    "axios": ("Axios", "library"),
    "zod": ("Zod", "library"),
    "prisma": ("Prisma", "database"),
    "@prisma/client": ("Prisma Client", "database"),
    "drizzle-orm": ("Drizzle ORM", "database"),
    "mongoose": ("MongoDB (Mongoose)", "database"),
    "pg": ("PostgreSQL (pg)", "database"),
    "mysql2": ("MySQL (mysql2)", "database"),
    "redis": ("Redis", "database"),
    "ioredis": ("Redis (ioredis)", "database"),
    "sqlite3": ("SQLite", "database"),
    "better-sqlite3": ("SQLite (better-sqlite3)", "database"),
    "typescript": ("TypeScript", "language"),
    "vite": ("Vite", "build_tool"),
    "webpack": ("Webpack", "build_tool"),
    "esbuild": ("esbuild", "build_tool"),
    "rollup": ("Rollup", "build_tool"),
    "turborepo": ("Turborepo", "build_tool"),
    "turbo": ("Turborepo", "build_tool"),
    "eslint": ("ESLint", "build_tool"),
    "prettier": ("Prettier", "build_tool"),
    "vitest": ("Vitest", "testing"),
    "jest": ("Jest", "testing"),
    "@playwright/test": ("Playwright", "testing"),
    "playwright": ("Playwright", "testing"),
    "cypress": ("Cypress", "testing"),
    "graphql": ("GraphQL", "library"),
    "socket.io": ("Socket.IO", "library"),
    "hyperframes": ("HyperFrames", "framework"),
}

_RUST_CRATES: dict[str, tuple[str, str]] = {
    "axum": ("Axum", "framework"),
    "actix-web": ("Actix Web", "framework"),
    "rocket": ("Rocket", "framework"),
    "warp": ("Warp", "framework"),
    "tokio": ("Tokio", "runtime"),
    "serde": ("Serde", "library"),
    "sqlx": ("SQLx", "database"),
    "diesel": ("Diesel", "database"),
    "rusqlite": ("SQLite (rusqlite)", "database"),
    "redis": ("Redis", "database"),
    "clap": ("Clap", "library"),
    "reqwest": ("Reqwest", "library"),
    "tonic": ("Tonic (gRPC)", "framework"),
}

_GO_MODULES: dict[str, tuple[str, str]] = {
    "github.com/gin-gonic/gin": ("Gin", "framework"),
    "github.com/gofiber/fiber": ("Fiber", "framework"),
    "github.com/labstack/echo": ("Echo", "framework"),
    "github.com/go-chi/chi": ("Chi", "framework"),
    "github.com/gorilla/mux": ("Gorilla Mux", "framework"),
    "gorm.io/gorm": ("GORM", "database"),
    "github.com/jackc/pgx": ("PostgreSQL (pgx)", "database"),
    "github.com/go-redis/redis": ("Redis", "database"),
    "github.com/redis/go-redis": ("Redis", "database"),
    "github.com/spf13/cobra": ("Cobra", "library"),
    "google.golang.org/grpc": ("gRPC", "framework"),
}

_JAVA_ARTIFACTS: dict[str, tuple[str, str]] = {
    "spring-boot-starter": ("Spring Boot", "framework"),
    "spring-boot-starter-web": ("Spring Boot Web", "framework"),
    "spring-boot-starter-data-jpa": ("Spring Data JPA", "database"),
    "spring-core": ("Spring Framework", "framework"),
    "quarkus": ("Quarkus", "framework"),
    "micronaut": ("Micronaut", "framework"),
    "hibernate-core": ("Hibernate", "database"),
    "postgresql": ("PostgreSQL", "database"),
    "mysql-connector": ("MySQL", "database"),
    "h2": ("H2 Database", "database"),
    "junit": ("JUnit", "testing"),
    "junit-jupiter": ("JUnit 5", "testing"),
    "mockito-core": ("Mockito", "testing"),
    "lombok": ("Lombok", "library"),
    "jackson-databind": ("Jackson", "library"),
}

_DOCKER_IMAGE_MAP: dict[str, tuple[str, str]] = {
    "postgres": ("PostgreSQL", "database"),
    "mysql": ("MySQL", "database"),
    "mariadb": ("MariaDB", "database"),
    "mongo": ("MongoDB", "database"),
    "redis": ("Redis", "database"),
    "elasticsearch": ("Elasticsearch", "database"),
    "rabbitmq": ("RabbitMQ", "infrastructure"),
    "kafka": ("Apache Kafka", "infrastructure"),
    "nginx": ("Nginx", "server"),
    "caddy": ("Caddy", "server"),
    "node": ("Node.js", "runtime"),
    "python": ("Python", "runtime"),
    "golang": ("Go", "runtime"),
    "rust": ("Rust", "runtime"),
    "openjdk": ("Java", "runtime"),
    "eclipse-temurin": ("Java (Temurin)", "runtime"),
    "grafana": ("Grafana", "infrastructure"),
    "prometheus": ("Prometheus", "infrastructure"),
    "qdrant": ("Qdrant", "database"),
    "minio": ("MinIO", "infrastructure"),
}

_REQ_LINE_RE = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]+\])?\s*([<>=!~]=?[^;\s#]+(?:\s*,\s*[<>=!~]=?[^;\s#]+)*)?"
)
_JS_IMPORT_RE = re.compile(
    r"""(?:import\s+.*?\s+from\s+|require\s*\(\s*)['"]([^'"]+)['"]""",
    re.MULTILINE,
)
_GO_IMPORT_RE = re.compile(r'^\s*(?:[A-Za-z0-9_]+\s+)?"([^"]+)"', re.MULTILINE)
_RUST_USE_RE = re.compile(r"^\s*(?:pub\s+)?use\s+([A-Za-z0-9_]+)::", re.MULTILINE)
_DOCKER_FROM_RE = re.compile(r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)", re.IGNORECASE)
_GO_MOD_REQUIRE_RE = re.compile(r"^\s*([A-Za-z0-9.\-_/]+)\s+(v[0-9][^\s]*)\s*$")
_GO_MOD_VERSION_RE = re.compile(r"^\s*go\s+([0-9]+\.[0-9]+(?:\.[0-9]+)?)\s*$")


class TechnologyDetector:
    """Deterministically detects technologies from manifests, configs, and language stats."""

    def detect(
        self,
        *,
        manifest_contents: dict[str, str],
        languages: dict[str, int] | None = None,
        source_contents: dict[str, str] | None = None,
    ) -> list[Technology]:
        """Run all deterministic parsers and return deduplicated technologies with evidence."""
        detected: list[Technology] = []

        # 1. Language statistics from GitHub
        if languages:
            total_bytes = sum(languages.values()) or 1
            for lang, byte_count in sorted(languages.items(), key=lambda item: item[1], reverse=True):
                share = (byte_count / total_bytes) * 100.0
                if share >= 1.0 or byte_count > 0:
                    detected.append(
                        Technology(
                            name=lang,
                            category="language",
                            version=None,
                            source_file="github:languages",
                            evidence=f"{byte_count:,} bytes ({share:.1f}% of repository language stats)",
                            confidence=0.95 if share >= 5.0 else 0.7,
                            evidence_classification=EvidenceClassification.DETECTED_LANGUAGE,
                        )
                    )

        # 2. Extract confirmed imports from sampled source files (if available)
        confirmed_python, confirmed_js, confirmed_go, confirmed_rust = _extract_confirmed_imports(
            source_contents or {}
        )

        # 3. Parse manifests and infrastructure configuration files
        for path, content in sorted(manifest_contents.items()):
            name_lower = PurePosixPath(path).name.lower()
            if name_lower == "package.json":
                detected.extend(self._parse_package_json(path, content, confirmed_js))
            elif name_lower.startswith("requirements") and name_lower.endswith(".txt"):
                detected.extend(self._parse_requirements_txt(path, content, confirmed_python))
            elif name_lower == "pyproject.toml":
                detected.extend(self._parse_pyproject_toml(path, content, confirmed_python))
            elif name_lower == "cargo.toml":
                detected.extend(self._parse_cargo_toml(path, content, confirmed_rust))
            elif name_lower == "go.mod":
                detected.extend(self._parse_go_mod(path, content, confirmed_go))
            elif name_lower == "pom.xml":
                detected.extend(self._parse_pom_xml(path, content))
            elif name_lower == "dockerfile" or name_lower.startswith("dockerfile.") or name_lower.endswith(".dockerfile"):
                detected.extend(self._parse_dockerfile(path, content))
            elif name_lower in {
                "docker-compose.yml",
                "docker-compose.yaml",
                "compose.yml",
                "compose.yaml",
            }:
                detected.extend(self._parse_docker_compose(path, content))

        return _deduplicate_technologies(detected)

    def _parse_package_json(
        self, path: str, content: str, confirmed_imports: dict[str, str]
    ) -> list[Technology]:
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            return []
        if not isinstance(data, dict):
            return []

        results: list[Technology] = []
        sections = (
            ("dependencies", data.get("dependencies")),
            ("devDependencies", data.get("devDependencies")),
            ("peerDependencies", data.get("peerDependencies")),
        )
        for section_name, deps in sections:
            if not isinstance(deps, dict):
                continue
            for pkg, version in deps.items():
                pkg_lower = str(pkg).lower()
                version_str = str(version) if version is not None else None
                meta = _JS_PACKAGES.get(pkg_lower)
                if meta is None:
                    continue
                display_name, category = meta
                usage_file = confirmed_imports.get(pkg_lower)
                if usage_file:
                    classification = EvidenceClassification.CONFIRMED_USAGE
                    evidence = f"Declared in {section_name} ({pkg}) and imported in {usage_file}"
                    confidence = 0.98
                else:
                    classification = EvidenceClassification.DECLARED_DEPENDENCY
                    evidence = f"Declared in {section_name} as '{pkg}': '{version_str or '*'}'"
                    confidence = 0.85
                results.append(
                    Technology(
                        name=display_name,
                        category=category,
                        version=version_str,
                        source_file=path,
                        evidence=evidence,
                        confidence=confidence,
                        evidence_classification=classification,
                    )
                )

        # Engines field (e.g., node >= 18)
        engines = data.get("engines")
        if isinstance(engines, dict):
            node_ver = engines.get("node")
            if isinstance(node_ver, str) and node_ver.strip():
                results.append(
                    Technology(
                        name="Node.js",
                        category="runtime",
                        version=node_ver.strip(),
                        source_file=path,
                        evidence=f"Specified in engines.node: '{node_ver.strip()}'",
                        confidence=0.95,
                        evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
                    )
                )

        return results

    def _parse_requirements_txt(
        self, path: str, content: str, confirmed_imports: dict[str, str]
    ) -> list[Technology]:
        results: list[Technology] = []
        for raw_line in content.splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            match = _REQ_LINE_RE.match(line)
            if not match:
                continue
            pkg_raw, version_spec = match.group(1), match.group(2)
            pkg_norm = _normalize_python_pkg(pkg_raw)
            meta = _PYTHON_PACKAGES.get(pkg_norm)
            if meta is None:
                continue
            display_name, category = meta
            usage_file = confirmed_imports.get(pkg_norm)
            if usage_file:
                classification = EvidenceClassification.CONFIRMED_USAGE
                evidence = f"Declared in {path} ({line}) and imported in {usage_file}"
                confidence = 0.98
            else:
                classification = EvidenceClassification.DECLARED_DEPENDENCY
                evidence = f"Declared requirement: {line}"
                confidence = 0.85
            results.append(
                Technology(
                    name=display_name,
                    category=category,
                    version=version_spec.strip() if version_spec else None,
                    source_file=path,
                    evidence=evidence,
                    confidence=confidence,
                    evidence_classification=classification,
                )
            )
        return results

    def _parse_pyproject_toml(
        self, path: str, content: str, confirmed_imports: dict[str, str]
    ) -> list[Technology]:
        try:
            data = tomllib.loads(content)
        except tomllib.TOMLDecodeError:
            return []

        results: list[Technology] = []
        project = data.get("project") if isinstance(data.get("project"), dict) else {}

        # requires-python
        requires_python = project.get("requires-python")
        if isinstance(requires_python, str) and requires_python.strip():
            results.append(
                Technology(
                    name="Python",
                    category="runtime",
                    version=requires_python.strip(),
                    source_file=path,
                    evidence=f"project.requires-python = '{requires_python.strip()}'",
                    confidence=0.95,
                    evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
                )
            )

        # PEP 621 dependencies
        dep_entries: list[tuple[str, str]] = []
        for dep in project.get("dependencies") or []:
            if isinstance(dep, str):
                dep_entries.append(("project.dependencies", dep))

        opt_deps = project.get("optional-dependencies")
        if isinstance(opt_deps, dict):
            for group, deps in opt_deps.items():
                if isinstance(deps, list):
                    for dep in deps:
                        if isinstance(dep, str):
                            dep_entries.append((f"project.optional-dependencies.{group}", dep))

        # Poetry dependencies
        poetry = (data.get("tool") or {}).get("poetry") if isinstance(data.get("tool"), dict) else None
        if isinstance(poetry, dict):
            for section in ("dependencies", "dev-dependencies"):
                deps = poetry.get(section)
                if isinstance(deps, dict):
                    for pkg, spec in deps.items():
                        if str(pkg).lower() == "python":
                            results.append(
                                Technology(
                                    name="Python",
                                    category="runtime",
                                    version=str(spec) if isinstance(spec, str) else None,
                                    source_file=path,
                                    evidence=f"tool.poetry.{section}.python = {spec!r}",
                                    confidence=0.95,
                                    evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
                                )
                            )
                            continue
                        ver = spec if isinstance(spec, str) else (spec.get("version") if isinstance(spec, dict) else None)
                        self._append_python_dep(results, path, f"tool.poetry.{section}", str(pkg), str(ver) if ver else None, confirmed_imports)

        # Build backend
        build_system = data.get("build-system")
        if isinstance(build_system, dict):
            for req in build_system.get("requires") or []:
                if isinstance(req, str):
                    match = _REQ_LINE_RE.match(req)
                    if match:
                        pkg_norm = _normalize_python_pkg(match.group(1))
                        meta = _PYTHON_PACKAGES.get(pkg_norm)
                        if meta:
                            results.append(
                                Technology(
                                    name=meta[0],
                                    category="build_tool",
                                    version=match.group(2).strip() if match.group(2) else None,
                                    source_file=path,
                                    evidence=f"build-system.requires: '{req}'",
                                    confidence=0.95,
                                    evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
                                )
                            )

        for section_name, dep_str in dep_entries:
            match = _REQ_LINE_RE.match(dep_str)
            if not match:
                continue
            self._append_python_dep(
                results,
                path,
                section_name,
                match.group(1),
                match.group(2).strip() if match.group(2) else None,
                confirmed_imports,
            )

        return results

    def _append_python_dep(
        self,
        results: list[Technology],
        path: str,
        section: str,
        pkg_raw: str,
        version: str | None,
        confirmed_imports: dict[str, str],
    ) -> None:
        pkg_norm = _normalize_python_pkg(pkg_raw)
        meta = _PYTHON_PACKAGES.get(pkg_norm)
        if meta is None:
            return
        display_name, category = meta
        usage_file = confirmed_imports.get(pkg_norm)
        if usage_file:
            classification = EvidenceClassification.CONFIRMED_USAGE
            evidence = f"Declared in {section} ({pkg_raw}) and imported in {usage_file}"
            confidence = 0.98
        else:
            classification = EvidenceClassification.DECLARED_DEPENDENCY
            evidence = f"Declared in {section}: {pkg_raw}{version or ''}"
            confidence = 0.85
        results.append(
            Technology(
                name=display_name,
                category=category,
                version=version,
                source_file=path,
                evidence=evidence,
                confidence=confidence,
                evidence_classification=classification,
            )
        )

    def _parse_cargo_toml(
        self, path: str, content: str, confirmed_imports: dict[str, str]
    ) -> list[Technology]:
        try:
            data = tomllib.loads(content)
        except tomllib.TOMLDecodeError:
            return []

        results: list[Technology] = [
            Technology(
                name="Cargo",
                category="build_tool",
                version=None,
                source_file=path,
                evidence="Cargo.toml manifest present",
                confidence=0.95,
                evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
            )
        ]

        pkg_section = data.get("package")
        if isinstance(pkg_section, dict) and pkg_section.get("edition"):
            results.append(
                Technology(
                    name="Rust",
                    category="language",
                    version=f"edition {pkg_section['edition']}",
                    source_file=path,
                    evidence=f"package.edition = '{pkg_section['edition']}'",
                    confidence=0.98,
                    evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
                )
            )

        for section in ("dependencies", "dev-dependencies", "build-dependencies"):
            deps = data.get(section)
            if not isinstance(deps, dict):
                continue
            for crate, spec in deps.items():
                crate_lower = str(crate).lower()
                meta = _RUST_CRATES.get(crate_lower)
                if meta is None:
                    continue
                version = spec if isinstance(spec, str) else (spec.get("version") if isinstance(spec, dict) else None)
                usage_key = crate_lower.replace("-", "_")
                usage_file = confirmed_imports.get(usage_key)
                if usage_file:
                    classification = EvidenceClassification.CONFIRMED_USAGE
                    evidence = f"Declared in {section} ({crate}) and used in {usage_file}"
                    confidence = 0.98
                else:
                    classification = EvidenceClassification.DECLARED_DEPENDENCY
                    evidence = f"Declared in {section}: {crate} = {version or '*'}"
                    confidence = 0.85
                results.append(
                    Technology(
                        name=meta[0],
                        category=meta[1],
                        version=str(version) if version else None,
                        source_file=path,
                        evidence=evidence,
                        confidence=confidence,
                        evidence_classification=classification,
                    )
                )
        return results

    def _parse_go_mod(
        self, path: str, content: str, confirmed_imports: dict[str, str]
    ) -> list[Technology]:
        results: list[Technology] = []
        for raw_line in content.splitlines():
            line = raw_line.split("//", 1)[0].strip()
            if not line:
                continue
            go_ver_match = _GO_MOD_VERSION_RE.match(line)
            if go_ver_match:
                results.append(
                    Technology(
                        name="Go",
                        category="language",
                        version=go_ver_match.group(1),
                        source_file=path,
                        evidence=f"go.mod specifies Go {go_ver_match.group(1)}",
                        confidence=0.98,
                        evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
                    )
                )
                continue
            req_line = line[8:].strip() if line.startswith("require ") else line
            req_match = _GO_MOD_REQUIRE_RE.match(req_line)
            if not req_match:
                continue
            mod_path, version = req_match.group(1), req_match.group(2)
            for prefix, (display_name, category) in _GO_MODULES.items():
                if mod_path == prefix or mod_path.startswith(prefix + "/"):
                    usage_file = _find_go_usage(prefix, confirmed_imports)
                    if usage_file:
                        classification = EvidenceClassification.CONFIRMED_USAGE
                        evidence = f"Required in go.mod ({mod_path} {version}) and imported in {usage_file}"
                        confidence = 0.98
                    else:
                        classification = EvidenceClassification.DECLARED_DEPENDENCY
                        evidence = f"Required module: {mod_path} {version}"
                        confidence = 0.85
                    results.append(
                        Technology(
                            name=display_name,
                            category=category,
                            version=version,
                            source_file=path,
                            evidence=evidence,
                            confidence=confidence,
                            evidence_classification=classification,
                        )
                    )
                    break
        return results

    def _parse_pom_xml(self, path: str, content: str) -> list[Technology]:
        try:
            root = ET.fromstring(content)
        except ET.ParseError:
            return []

        results: list[Technology] = [
            Technology(
                name="Maven",
                category="build_tool",
                version=None,
                source_file=path,
                evidence="pom.xml build descriptor present",
                confidence=0.95,
                evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
            )
        ]

        # Strip XML namespace if present
        ns_match = re.match(r"^\{([^}]+)\}", root.tag)
        ns = f"{{{ns_match.group(1)}}}" if ns_match else ""

        props: dict[str, str] = {}
        props_elem = root.find(f"{ns}properties")
        if props_elem is not None:
            for child in props_elem:
                tag = child.tag.replace(ns, "")
                if child.text:
                    props[tag] = child.text.strip()
            java_ver = props.get("java.version") or props.get("maven.compiler.release") or props.get("maven.compiler.source")
            if java_ver:
                results.append(
                    Technology(
                        name="Java",
                        category="language",
                        version=java_ver,
                        source_file=path,
                        evidence=f"Configured in pom.xml properties ({java_ver})",
                        confidence=0.95,
                        evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
                    )
                )

        for dep in root.findall(f".//{ns}dependency"):
            artifact_elem = dep.find(f"{ns}artifactId")
            version_elem = dep.find(f"{ns}version")
            if artifact_elem is None or not artifact_elem.text:
                continue
            artifact = artifact_elem.text.strip().lower()
            raw_ver = version_elem.text.strip() if version_elem is not None and version_elem.text else None
            if raw_ver and raw_ver.startswith("${") and raw_ver.endswith("}"):
                raw_ver = props.get(raw_ver[2:-1], raw_ver)

            for key, (display_name, category) in sorted(
                _JAVA_ARTIFACTS.items(), key=lambda item: len(item[0]), reverse=True
            ):
                if key in artifact:
                    results.append(
                        Technology(
                            name=display_name,
                            category=category,
                            version=raw_ver,
                            source_file=path,
                            evidence=f"Maven dependency artifactId='{artifact_elem.text.strip()}'",
                            confidence=0.85,
                            evidence_classification=EvidenceClassification.DECLARED_DEPENDENCY,
                        )
                    )
                    break

        return results

    def _parse_dockerfile(self, path: str, content: str) -> list[Technology]:
        results: list[Technology] = [
            Technology(
                name="Docker",
                category="infrastructure",
                version=None,
                source_file=path,
                evidence="Dockerfile present",
                confidence=0.98,
                evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
            )
        ]
        for line in content.splitlines():
            match = _DOCKER_FROM_RE.match(line)
            if not match:
                continue
            image_ref = match.group(1)
            image_tech = _parse_docker_image(image_ref, path, f"FROM {image_ref}")
            if image_tech:
                results.append(image_tech)
        return results

    def _parse_docker_compose(self, path: str, content: str) -> list[Technology]:
        try:
            data = yaml.safe_load(content)
        except yaml.YAMLError:
            return []
        if not isinstance(data, dict):
            return []

        results: list[Technology] = [
            Technology(
                name="Docker Compose",
                category="infrastructure",
                version=str(data["version"]) if "version" in data and data["version"] is not None else None,
                source_file=path,
                evidence=f"Compose definition with {len(data.get('services') or {})} service(s)",
                confidence=0.98,
                evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
            )
        ]

        services = data.get("services")
        if isinstance(services, dict):
            for service_name, service_cfg in services.items():
                if not isinstance(service_cfg, dict):
                    continue
                image = service_cfg.get("image")
                if isinstance(image, str) and image.strip():
                    image_tech = _parse_docker_image(
                        image.strip(),
                        path,
                        f"services.{service_name}.image = '{image.strip()}'",
                    )
                    if image_tech:
                        results.append(image_tech)

        return results


def _parse_docker_image(image_ref: str, source_file: str, evidence: str) -> Technology | None:
    cleaned = image_ref.split("@", 1)[0]
    name_part, _, tag_part = cleaned.partition(":")
    base_name = name_part.rsplit("/", 1)[-1].lower()
    version = tag_part.strip() or None
    for key, (display_name, category) in _DOCKER_IMAGE_MAP.items():
        if base_name == key or base_name.startswith(key + "-"):
            return Technology(
                name=display_name,
                category=category,
                version=version,
                source_file=source_file,
                evidence=evidence,
                confidence=0.9,
                evidence_classification=EvidenceClassification.CONFIGURED_INFRASTRUCTURE,
            )
    return None


def _normalize_python_pkg(name: str) -> str:
    return name.strip().lower().replace("_", "-")


def _extract_confirmed_imports(
    source_contents: dict[str, str],
) -> tuple[dict[str, str], dict[str, str], dict[str, str], dict[str, str]]:
    """Return maps of normalized package/module name -> source file where imported."""
    py_imports: dict[str, str] = {}
    js_imports: dict[str, str] = {}
    go_imports: dict[str, str] = {}
    rust_imports: dict[str, str] = {}

    for path, content in source_contents.items():
        ext = PurePosixPath(path).suffix.lower()
        if ext == ".py":
            try:
                tree = ast.parse(content)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                top_name: str | None = None
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top_name = alias.name.split(".", 1)[0].lower()
                        norm = _PYTHON_IMPORT_ALIASES.get(top_name, _normalize_python_pkg(top_name))
                        py_imports.setdefault(norm, path)
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    top_name = node.module.split(".", 1)[0].lower()
                    norm = _PYTHON_IMPORT_ALIASES.get(top_name, _normalize_python_pkg(top_name))
                    py_imports.setdefault(norm, path)
        elif ext in {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}:
            for match in _JS_IMPORT_RE.finditer(content):
                spec = match.group(1)
                if spec.startswith(".") or spec.startswith("/"):
                    continue
                if spec.startswith("@"):
                    parts = spec.split("/")
                    pkg = "/".join(parts[:2]).lower() if len(parts) >= 2 else spec.lower()
                else:
                    pkg = spec.split("/", 1)[0].lower()
                js_imports.setdefault(pkg, path)
        elif ext == ".go":
            for match in _GO_IMPORT_RE.finditer(content):
                go_imports.setdefault(match.group(1), path)
        elif ext == ".rs":
            for match in _RUST_USE_RE.finditer(content):
                rust_imports.setdefault(match.group(1).lower(), path)

    return py_imports, js_imports, go_imports, rust_imports


def _find_go_usage(prefix: str, confirmed_imports: dict[str, str]) -> str | None:
    for imported_path, source_file in confirmed_imports.items():
        if imported_path == prefix or imported_path.startswith(prefix + "/"):
            return source_file
    return None


_CLASSIFICATION_PRIORITY = {
    EvidenceClassification.CONFIRMED_USAGE: 4,
    EvidenceClassification.CONFIGURED_INFRASTRUCTURE: 3,
    EvidenceClassification.DETECTED_LANGUAGE: 2,
    EvidenceClassification.DECLARED_DEPENDENCY: 1,
}

_CONTEXT_PRIORITY = {
    TechnologyContext.CORE_RUNTIME: 6,
    TechnologyContext.BUILD_OR_DEPLOYMENT: 5,
    TechnologyContext.TESTING: 4,
    TechnologyContext.DEVELOPMENT: 3,
    TechnologyContext.DOCUMENTATION: 2,
    TechnologyContext.EXAMPLE_OR_DEMO: 1,
}


def classify_technology_context(tech: Technology) -> TechnologyContext:
    """Infer the contextual role of a technology strictly from source path, category, and evidence."""
    src_lower = tech.source_file.replace("\\", "/").lower()
    parts = [p for p in PurePosixPath(src_lower).parts]
    ev_lower = tech.evidence.lower()

    # Path-based context takes highest precedence for isolated subtrees (examples, docs, tests).
    if any(p in {"example", "examples", "demo", "demos", "sample", "samples", "sandbox", "tutorial", "tutorials"} for p in parts[:-1]):
        return TechnologyContext.EXAMPLE_OR_DEMO
    if any(p in {"doc", "docs", "documentation", "site"} for p in parts[:-1]):
        return TechnologyContext.DOCUMENTATION
    if any(p in {"test", "tests", "__tests__", "spec", "specs", "e2e"} for p in parts[:-1]):
        return TechnologyContext.TESTING

    # Testing dependencies
    name_lower = PurePosixPath(src_lower).name
    if (
        tech.category == "testing"
        or "optional-dependencies.test" in ev_lower
        or "optional-dependencies.tests" in ev_lower
        or "optional-dependencies.testing" in ev_lower
        or "requirements-test" in name_lower
        or "requirements_test" in name_lower
    ):
        return TechnologyContext.TESTING

    # Development dependencies
    if (
        "devdependencies" in ev_lower
        or "dev-dependencies" in ev_lower
        or "optional-dependencies.dev" in ev_lower
        or "optional-dependencies.lint" in ev_lower
        or "optional-dependencies.typing" in ev_lower
        or "requirements-dev" in name_lower
        or "requirements_dev" in name_lower
    ):
        return TechnologyContext.DEVELOPMENT

    # Documentation tooling
    if (
        "optional-dependencies.doc" in ev_lower
        or "optional-dependencies.docs" in ev_lower
        or "requirements-doc" in name_lower
        or "requirements_doc" in name_lower
    ):
        return TechnologyContext.DOCUMENTATION

    # Build / deployment / container / CI infrastructure
    if (
        name_lower == "dockerfile"
        or name_lower.startswith("dockerfile.")
        or name_lower.endswith(".dockerfile")
        or name_lower in {"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"}
        or src_lower.startswith(".github/workflows/")
        or "build-system.requires" in ev_lower
        or "build-dependencies" in ev_lower
        or tech.category in {"build_tool", "infrastructure"}
    ):
        return TechnologyContext.BUILD_OR_DEPLOYMENT

    return TechnologyContext.CORE_RUNTIME


def _deduplicate_technologies(items: list[Technology]) -> list[Technology]:
    """Deduplicate by (name.lower(), category), keeping the strongest context and evidence."""
    best: dict[tuple[str, str], Technology] = {}
    for raw_item in items:
        item = raw_item.model_copy(update={"context": classify_technology_context(raw_item)})
        key = (item.name.lower(), item.category)
        existing = best.get(key)
        if existing is None:
            best[key] = item
            continue
        new_rank = (
            _CONTEXT_PRIORITY[item.context],
            _CLASSIFICATION_PRIORITY[item.evidence_classification],
            item.confidence,
            bool(item.version),
        )
        old_rank = (
            _CONTEXT_PRIORITY[existing.context],
            _CLASSIFICATION_PRIORITY[existing.evidence_classification],
            existing.confidence,
            bool(existing.version),
        )
        if new_rank > old_rank:
            if item.version is None and existing.version is not None:
                item = item.model_copy(update={"version": existing.version})
            best[key] = item
        elif existing.version is None and item.version is not None:
            best[key] = existing.model_copy(update={"version": item.version})

    return sorted(
        best.values(),
        key=lambda t: (t.category, -t.confidence, t.name.lower()),
    )
