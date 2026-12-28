"""Deterministic, evidence-backed repository classification."""

from __future__ import annotations

from backend.models.generation import RepositoryCategory, RepositoryClassification
from backend.models.repository import RepositoryProfile, TechnologyContext

_FRAMEWORK_HINTS = (
    "framework",
    "library",
    "sdk",
    "toolkit",
    "package",
    "module",
    "micro framework",
    "microframework",
    "client library",
)
_CLI_HINTS = ("cli", "command-line", "command line", "terminal tool")
_ML_TECHS = frozenset({"pytorch", "tensorflow", "scikit-learn", "hugging face transformers"})
_FRONTEND_APP_TECHS = frozenset({"next.js", "nuxt", "sveltekit", "angular", "astro", "react", "vue.js", "svelte"})
_API_TECHS = frozenset({"fastapi", "django", "flask", "express", "fastify", "nestjs", "gin", "fiber", "echo", "axum", "actix web", "spring boot web"})
_DOCS_HOST_FRAGMENTS = ("readthedocs", "palletsprojects.com", "github.io", "docs.", "mintlify", "docusaurus")


def classify_repository(profile: RepositoryProfile) -> RepositoryClassification:
    """Classify a repository strictly from indexed metadata, manifests, and technologies."""
    reasons: list[str] = []
    desc = (profile.description or "").lower()
    readme_head = (profile.readme or "")[:1500].lower()
    topics = {t.lower() for t in profile.metadata.topics}
    core_techs = {
        t.name.lower()
        for t in profile.technologies
        if t.context == TechnologyContext.CORE_RUNTIME
    }
    build_techs = {
        t.name.lower()
        for t in profile.technologies
        if t.context == TechnologyContext.BUILD_OR_DEPLOYMENT
    }
    file_paths = {f.path.lower() for f in profile.files if f.included}

    has_pyproject = "pyproject.toml" in file_paths
    has_src_layout = any(p.startswith("src/") for p in file_paths)
    has_dockerfile = any(p.endswith("dockerfile") or p.startswith("dockerfile.") for p in file_paths)
    has_k8s_or_tf = any(p.endswith((".tf", ".tfvars")) or "helm" in p or "k8s/" in p for p in file_paths)
    has_mobile_files = any(
        p.endswith((".xcodeproj", ".pbxproj", "androidmanifest.xml", "pubspec.yaml"))
        for p in file_paths
    )
    has_app_deploy_url = any(
        not any(frag in u.lower() for frag in _DOCS_HOST_FRAGMENTS)
        for u in profile.deployment_urls
    )

    # 1. Explicit library / framework evidence (important: check BEFORE web/API keywords!)
    if (
        any(h in desc for h in _FRAMEWORK_HINTS)
        or ({"framework", "library", "sdk", "microframework"} & topics)
        or (has_pyproject and has_src_layout and not has_dockerfile and profile.identity.repo.lower() in core_techs)
    ):
        reasons.append("Description, topics, or package structure identifies this as a library or framework.")
        return RepositoryClassification(
            category=RepositoryCategory.LIBRARY_OR_FRAMEWORK,
            confidence=0.9,
            has_deployed_app_evidence=False,
            reasons=reasons,
        )

    # 2. Mobile application
    if has_mobile_files or "mobile" in topics or "ios" in topics or "android" in topics:
        reasons.append("Mobile project files or topics detected.")
        return RepositoryClassification(
            category=RepositoryCategory.MOBILE_APPLICATION,
            confidence=0.85,
            has_deployed_app_evidence=False,
            reasons=reasons,
        )

    # 3. Machine learning project
    if core_techs & _ML_TECHS or "machine-learning" in topics or "llm" in topics:
        reasons.append(f"Core ML technologies or topics detected: {sorted(core_techs & _ML_TECHS) or sorted(topics)}.")
        return RepositoryClassification(
            category=RepositoryCategory.MACHINE_LEARNING_PROJECT,
            confidence=0.82,
            has_deployed_app_evidence=has_app_deploy_url and has_dockerfile,
            reasons=reasons,
        )

    # 4. Infrastructure
    if has_k8s_or_tf or "terraform" in topics or "kubernetes" in topics:
        reasons.append("Infrastructure-as-code files or topics detected.")
        return RepositoryClassification(
            category=RepositoryCategory.INFRASTRUCTURE,
            confidence=0.8,
            has_deployed_app_evidence=False,
            reasons=reasons,
        )

    # 5. CLI tool
    if any(h in desc for h in _CLI_HINTS) or "cli" in topics:
        reasons.append("CLI description or topic evidence detected.")
        return RepositoryClassification(
            category=RepositoryCategory.CLI_TOOL,
            confidence=0.82,
            has_deployed_app_evidence=False,
            reasons=reasons,
        )

    # 6. Web application
    if (core_techs & _FRONTEND_APP_TECHS) or (
        "web app" in desc or "web application" in desc or "dashboard" in desc
    ):
        reasons.append(
            f"Frontend application stack or web app description detected: {sorted(core_techs & _FRONTEND_APP_TECHS)}."
        )
        return RepositoryClassification(
            category=RepositoryCategory.WEB_APPLICATION,
            confidence=0.8,
            has_deployed_app_evidence=has_app_deploy_url or has_dockerfile,
            reasons=reasons,
        )

    # 7. API service
    if (core_techs & _API_TECHS) and (has_dockerfile or "docker" in build_techs or "api" in desc or "service" in desc):
        reasons.append(f"API framework with service/deployment evidence detected: {sorted(core_techs & _API_TECHS)}.")
        return RepositoryClassification(
            category=RepositoryCategory.API_SERVICE,
            confidence=0.78,
            has_deployed_app_evidence=has_app_deploy_url,
            reasons=reasons,
        )

    # 8. Developer tooling
    if "linter" in desc or "formatter" in desc or "developer tool" in readme_head or "devtools" in topics:
        reasons.append("Developer tooling description or topic detected.")
        return RepositoryClassification(
            category=RepositoryCategory.DEVELOPER_TOOLING,
            confidence=0.7,
            has_deployed_app_evidence=False,
            reasons=reasons,
        )

    reasons.append("Insufficient decisive evidence for a specialized repository category.")
    return RepositoryClassification(
        category=RepositoryCategory.OTHER_OR_UNKNOWN,
        confidence=0.4,
        has_deployed_app_evidence=False,
        reasons=reasons,
    )
