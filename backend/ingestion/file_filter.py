"""File filtering, classification, and download budget enforcement."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath

from backend.models.repository import RepositoryFile

EXCLUDED_DIRS = frozenset(
    {
        "node_modules",
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        ".env",
        "__pypackages__",
        ".tox",
        ".nox",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".cache",
        ".parcel-cache",
        ".turbo",
        "dist",
        "build",
        "out",
        "target",
        ".next",
        ".nuxt",
        ".output",
        ".svelte-kit",
        "coverage",
        "htmlcov",
        "eggs",
        ".eggs",
        "vendor",
    }
)

LOCKFILE_NAMES = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "bun.lockb",
        "bun.lock",
        "poetry.lock",
        "pipfile.lock",
        "uv.lock",
        "cargo.lock",
        "composer.lock",
        "gemfile.lock",
        "go.sum",
        "podfile.lock",
    }
)

BINARY_EXTENSIONS = frozenset(
    {
        # Images
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".ico",
        ".webp",
        ".tiff",
        ".tif",
        ".psd",
        ".avif",
        # Audio / Video
        ".mp3",
        ".wav",
        ".ogg",
        ".flac",
        ".aac",
        ".m4a",
        ".mp4",
        ".mov",
        ".avi",
        ".mkv",
        ".webm",
        ".wmv",
        # Fonts
        ".ttf",
        ".otf",
        ".woff",
        ".woff2",
        ".eot",
        # Archives & executables
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".jar",
        ".war",
        ".ear",
        ".whl",
        ".exe",
        ".dll",
        ".so",
        ".dylib",
        ".bin",
        ".wasm",
        ".class",
        ".pyc",
        ".pyo",
        ".o",
        ".obj",
        ".a",
        ".lib",
        # Documents & databases
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".mdb",
    }
)

MODEL_AND_DATASET_EXTENSIONS = frozenset(
    {
        ".pt",
        ".pth",
        ".ckpt",
        ".safetensors",
        ".onnx",
        ".tflite",
        ".pb",
        ".h5",
        ".hdf5",
        ".parquet",
        ".feather",
        ".arrow",
        ".npy",
        ".npz",
        ".pkl",
        ".pickle",
        ".joblib",
        ".gguf",
        ".ggml",
    }
)

GENERATED_SUFFIXES = (
    ".min.js",
    ".min.css",
    ".min.mjs",
    ".min.cjs",
    ".bundle.js",
    ".bundle.css",
    ".js.map",
    ".css.map",
    ".map",
    ".pb.go",
    "_pb2.py",
    "_pb2_grpc.py",
    ".g.dart",
    ".freezed.dart",
)

MANIFEST_NAMES = frozenset(
    {
        "package.json",
        "requirements.txt",
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "pipfile",
        "cargo.toml",
        "go.mod",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
        "gemfile",
        "composer.json",
        "deno.json",
        "deno.jsonc",
    }
)

CONFIG_NAMES = frozenset(
    {
        "dockerfile",
        "docker-compose.yml",
        "docker-compose.yaml",
        "compose.yml",
        "compose.yaml",
        "tsconfig.json",
        "jsconfig.json",
        "vite.config.js",
        "vite.config.ts",
        "vite.config.mjs",
        "next.config.js",
        "next.config.ts",
        "next.config.mjs",
        "nuxt.config.ts",
        "nuxt.config.js",
        "webpack.config.js",
        "webpack.config.ts",
        "tailwind.config.js",
        "tailwind.config.ts",
        "makefile",
        "procfile",
        "vercel.json",
        "netlify.toml",
        "render.yaml",
        "fly.toml",
        ".env.example",
        "alembic.ini",
        "pytest.ini",
        "tox.ini",
    }
)

README_NAMES = frozenset({"readme", "readme.md", "readme.rst", "readme.txt", "readme.markdown"})

ENTRYPOINT_NAMES = frozenset(
    {
        "main.py",
        "app.py",
        "wsgi.py",
        "asgi.py",
        "manage.py",
        "server.py",
        "__main__.py",
        "index.js",
        "index.ts",
        "index.mjs",
        "main.js",
        "main.ts",
        "server.js",
        "server.ts",
        "app.js",
        "app.ts",
        "app.jsx",
        "app.tsx",
        "main.jsx",
        "main.tsx",
        "main.go",
        "main.rs",
        "lib.rs",
        "application.java",
        "program.cs",
    }
)

SOURCE_EXTENSIONS = frozenset(
    {
        ".py",
        ".pyi",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".ts",
        ".tsx",
        ".go",
        ".rs",
        ".java",
        ".kt",
        ".kts",
        ".scala",
        ".cs",
        ".fs",
        ".rb",
        ".php",
        ".c",
        ".h",
        ".cpp",
        ".cc",
        ".hpp",
        ".swift",
        ".dart",
        ".ex",
        ".exs",
        ".erl",
        ".sh",
        ".ps1",
        ".sql",
        ".graphql",
        ".gql",
        ".proto",
        ".html",
        ".css",
        ".scss",
        ".vue",
        ".svelte",
        ".astro",
    }
)


@dataclass
class DownloadBudget:
    """Tracks configurable byte and file download safeguards."""

    max_file_size_bytes: int
    max_total_download_bytes: int
    bytes_used: int = 0
    files_downloaded: int = 0

    def can_download(self, estimated_size: int | None) -> bool:
        if estimated_size is not None and estimated_size > self.max_file_size_bytes:
            return False
        if estimated_size is not None and (self.bytes_used + estimated_size) > self.max_total_download_bytes:
            return False
        return self.bytes_used < self.max_total_download_bytes

    def reserve(self, actual_size: int) -> bool:
        if actual_size > self.max_file_size_bytes:
            return False
        if self.bytes_used + actual_size > self.max_total_download_bytes:
            return False
        self.bytes_used += actual_size
        self.files_downloaded += 1
        return True


def is_manifest_file(path: str) -> bool:
    name = PurePosixPath(path).name.lower()
    if name in MANIFEST_NAMES:
        return True
    if name.startswith("requirements") and name.endswith(".txt"):
        return True
    if name.endswith(".csproj") or name.endswith(".fsproj"):
        return True
    return False


def is_config_file(path: str) -> bool:
    lower_path = path.lower()
    name = PurePosixPath(path).name.lower()
    if name in CONFIG_NAMES:
        return True
    if name.startswith("dockerfile.") or name.endswith(".dockerfile"):
        return True
    if lower_path.startswith(".github/workflows/") and (
        name.endswith(".yml") or name.endswith(".yaml")
    ):
        return True
    return False


def is_readme_file(path: str) -> bool:
    return PurePosixPath(path).name.lower() in README_NAMES


def is_entrypoint_file(path: str) -> bool:
    parts = PurePosixPath(path).parts
    name = parts[-1].lower() if parts else ""
    if name not in ENTRYPOINT_NAMES:
        return False
    # Treat root files and common source roots as entrypoints.
    if len(parts) == 1:
        return True
    if len(parts) == 2 and parts[0].lower() in {"src", "app", "backend", "server", "cmd"}:
        return True
    if len(parts) == 3 and parts[0].lower() == "cmd":
        return True
    return False


def is_source_file(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in SOURCE_EXTENSIONS


def classify_and_filter_entry(
    *,
    path: str,
    size: int | None,
    sha: str | None,
    entry_type: str = "blob",
    max_file_size_bytes: int = 262_144,
) -> RepositoryFile:
    """Classify a single Git tree entry and decide if it should be included for analysis."""
    posix = PurePosixPath(path)
    parts_lower = [part.lower() for part in posix.parts]
    name_lower = posix.name.lower()
    ext_lower = posix.suffix.lower()

    is_manifest = is_manifest_file(path)
    is_config = is_config_file(path)
    is_readme = is_readme_file(path)
    is_entrypoint = is_entrypoint_file(path)

    exclusion_reason: str | None = None

    # Directory-based exclusions
    for dir_part in parts_lower[:-1]:
        if dir_part in EXCLUDED_DIRS or dir_part.endswith(".egg-info"):
            exclusion_reason = f"excluded_directory:{dir_part}"
            break

    # File-level exclusions
    if exclusion_reason is None:
        if name_lower in LOCKFILE_NAMES:
            exclusion_reason = "lockfile"
        elif any(name_lower.endswith(suffix) for suffix in GENERATED_SUFFIXES):
            exclusion_reason = "generated_or_minified"
        elif ext_lower in BINARY_EXTENSIONS:
            exclusion_reason = "binary_file"
        elif ext_lower in MODEL_AND_DATASET_EXTENSIONS:
            exclusion_reason = "dataset_or_model_weight"
        elif size is not None and size > max_file_size_bytes and not (is_manifest or is_readme):
            exclusion_reason = "exceeds_max_file_size"

    return RepositoryFile(
        path=path,
        size=size,
        sha=sha,
        entry_type="tree" if entry_type == "tree" else "blob",
        extension=ext_lower,
        included=exclusion_reason is None,
        exclusion_reason=exclusion_reason,
        is_manifest=is_manifest,
        is_config=is_config,
        is_readme=is_readme,
        is_entrypoint=is_entrypoint,
        content_downloaded=False,
    )
