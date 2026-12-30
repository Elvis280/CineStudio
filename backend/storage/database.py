"""Minimal persistent storage + session memory for RepoSketch.

SQLite (`data/reposketch.db`) persists ONLY finished generated videos:
- job_id, repository_url, owner, repo, commit_sha, title, status
- video_path, video_duration_seconds, video_size_bytes, created_at, updated_at, job_json

Active jobs and stages use atomic JSON checkpoint files for crash recovery.
Repository analysis and response caches are bounded session memory; provider
quota accounting is separate from disposable application caches.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from backend.models.architecture import ArchitectureArtifact
from backend.models.knowledge_graph import KnowledgeGraph
from backend.models.repository import RepositoryProfile, Technology, TechnologyContext

logger = logging.getLogger(__name__)
_MAX_PENDING = 64
_MAX_REPOS = 24
_MAX_VERSIONS = 3
_MAX_SEMANTIC = 512
_MAX_SCREENSHOTS = 64


def _cap(mapping, maximum):
    while len(mapping) > maximum:
        mapping.pop(next(iter(mapping)))


_FINISHED_STATUSES = {"completed", "completed_with_warnings"}

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS generated_videos (
    job_id TEXT PRIMARY KEY,
    repository_url TEXT NOT NULL,
    owner TEXT NOT NULL,
    repo TEXT NOT NULL,
    owner_lower TEXT NOT NULL,
    repo_lower TEXT NOT NULL,
    commit_sha TEXT,
    title TEXT,
    status TEXT NOT NULL,
    video_path TEXT,
    video_duration_seconds REAL,
    video_size_bytes INTEGER,
    job_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_generated_videos_repo
    ON generated_videos(owner_lower, repo_lower, updated_at);
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class RepositoryDatabase:
    """Minimal SQLite persistence for finished videos + thread-safe session memory."""

    def __init__(self, database_path: Path | str) -> None:
        self._path = Path(database_path)
        self._lock = threading.RLock()
        self._checkpoint_dir = self._path.with_suffix(".checkpoints")
        self._initialized = False

        # Session memory (cleared automatically when process restarts)
        self._profiles: dict[tuple[str, str], dict[str, RepositoryProfile]] = {}
        self._latest_profile_commit: dict[tuple[str, str], str] = {}
        self._architectures: dict[tuple[str, str], list[ArchitectureArtifact]] = {}
        self._graphs: dict[tuple[str, str], list[KnowledgeGraph]] = {}
        self._semantic_cache: dict[str, dict] = {}
        self._screenshots: dict[str, object] = {}
        self._screenshot_by_key: dict[str, str] = {}

        self._active_jobs: dict[str, dict] = {}  # job_id -> {"json": str, "locked_by": str|None, "status": str, "owner_lower": str, "repo_lower": str, "updated_at": str}
        self._job_stages: dict[str, dict[str, object]] = {}

        self._quota: dict[tuple[str, str, str, str], list[int]] = {}  # -> [requests, tokens]
        self._llm_cache: dict[str, dict] = {}  # key -> {"response_json": str, "created_at": str, "last_hit_at": str|None, "hit_count": int}

    @property
    def path(self) -> Path:
        return self._path

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._path))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def initialize(self) -> None:
        with self._lock:
            with self._connect() as conn:
                conn.executescript(_SCHEMA_SQL)
                finished = {r["job_id"] for r in conn.execute("SELECT job_id FROM generated_videos")}
            if self._initialized:
                return
            self._initialized = True
            from backend.models.video_job import VideoGenerationJob, StageExecutionResult, STAGE_ORDER
            for path in sorted(self._checkpoint_dir.glob("*.json")):
                try:
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    job = VideoGenerationJob.model_validate(payload["job"])
                    if path.stem != job.job_id:
                        continue
                    if job.job_id in finished:
                        path.unlink(missing_ok=True)
                        continue
                    if job.status.value in _FINISHED_STATUSES:
                        continue
                    job.locked_by = None
                    self._active_jobs[job.job_id] = self._entry(job)
                    stages = {x.stage.value: x for x in map(StageExecutionResult.model_validate, payload["stages"])}
                    self._job_stages[job.job_id] = {
                        st.value: stages.get(st.value, StageExecutionResult(job_id=job.job_id, stage=st))
                        for st in STAGE_ORDER
                    }
                    # Rehydrate only artifacts required by an interrupted job, not the global cache.
                    profile_path = Path(job.output_dir) / "repository" / "profile.json"
                    if profile_path.is_file():
                        self.save_profile(RepositoryProfile.model_validate_json(profile_path.read_text(encoding="utf-8")))
                    arch_path = Path(job.output_dir) / "architecture" / "architecture.json"
                    if arch_path.is_file():
                        self.save_architecture(ArchitectureArtifact.model_validate_json(arch_path.read_text(encoding="utf-8")))
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    logger.warning("Could not reload job checkpoint %s: %s", path.name, type(exc).__name__)

    def _checkpoint_path(self, job_id: str) -> Path:
        if not re.fullmatch(r"[A-Za-z0-9_-]+", job_id):
            raise ValueError("Invalid job identifier.")
        return self._checkpoint_dir / (job_id + ".json")

    @staticmethod
    def _entry(job, locked_by=None):
        return {"json": job.model_copy(update={"locked_by": locked_by}).model_dump_json(),
                "locked_by": locked_by, "status": job.status.value,
                "owner_lower": job.owner.lower(), "repo_lower": job.repo.lower(),
                "updated_at": job.updated_at.isoformat()}

    def _write_checkpoint(self, job_id):
        entry = self._active_jobs.get(job_id)
        if entry is None or entry["status"] in _FINISHED_STATUSES:
            return
        path = self._checkpoint_path(job_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_suffix(".tmp")
        payload = {"job": json.loads(entry["json"]),
                   "stages": [v.model_dump(mode="json") for v in self._job_stages.get(job_id, {}).values()]}
        temp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        temp.replace(path)

    def _forget_finished(self, job_id):
        self._checkpoint_path(job_id).unlink(missing_ok=True)
        self._active_jobs.pop(job_id, None)
        self._job_stages.pop(job_id, None)

    def _persist_final_stages(self, job):
        stages = self._job_stages.get(job.job_id)
        if stages and job.output_dir and Path(job.output_dir).is_dir():
            target = Path(job.output_dir) / "stages.json"
            temp = target.with_suffix(".tmp")
            temp.write_text(json.dumps([v.model_dump(mode="json") for v in stages.values()]), encoding="utf-8")
            temp.replace(target)

    # ------------------------------------------------------------------
    # Session Memory: Semantic Parse Cache
    # ------------------------------------------------------------------
    def get_semantic_parse(self, cache_key: str) -> dict | None:
        with self._lock:
            val = self._semantic_cache.get(cache_key)
            return json.loads(json.dumps(val)) if val is not None else None

    def save_semantic_parse(self, cache_key: str, repository_identity: str, commit_sha: str, parsed: dict) -> None:
        with self._lock:
            self._semantic_cache[cache_key] = json.loads(json.dumps(parsed))
            _cap(self._semantic_cache, _MAX_SEMANTIC)

    # ------------------------------------------------------------------
    # Session Memory: Repositories, Files, Technologies
    # ------------------------------------------------------------------
    def save_profile(self, profile: RepositoryProfile) -> None:
        key = (profile.identity.owner.lower(), profile.identity.repo.lower())
        with self._lock:
            bucket = self._profiles.setdefault(key, {})
            bucket.pop(profile.commit_sha, None)
            bucket[profile.commit_sha] = profile.model_copy(deep=True)
            self._latest_profile_commit[key] = profile.commit_sha
            _cap(bucket, _MAX_VERSIONS)
            _cap(self._profiles, _MAX_REPOS)
            for stale in set(self._latest_profile_commit) - self._profiles.keys():
                self._latest_profile_commit.pop(stale, None)

    def get_profile_by_commit(self, owner: str, repo: str, commit_sha: str) -> RepositoryProfile | None:
        key = (owner.lower(), repo.lower())
        with self._lock:
            p = self._profiles.get(key, {}).get(commit_sha)
            if p is None:
                return None
            out = p.model_copy(deep=True)
            out.from_cache = True
            return out

    def get_latest_profile(self, owner: str, repo: str) -> RepositoryProfile | None:
        key = (owner.lower(), repo.lower())
        with self._lock:
            sha = self._latest_profile_commit.get(key)
            if not sha:
                return None
            p = self._profiles.get(key, {}).get(sha)
            if p is None:
                return None
            out = p.model_copy(deep=True)
            out.from_cache = True
            return out

    def get_technologies(
        self,
        owner: str,
        repo: str,
        commit_sha: str | None = None,
        *,
        context: TechnologyContext | None = None,
    ) -> list[Technology] | None:
        profile = (
            self.get_profile_by_commit(owner, repo, commit_sha)
            if commit_sha
            else self.get_latest_profile(owner, repo)
        )
        if profile is None:
            return None
        techs = list(profile.technologies)
        if context is not None:
            techs = [t for t in techs if t.context == context]
        return techs

    # ------------------------------------------------------------------
    # Session Memory: Architecture Artifacts (GitDiagram / Manual)
    # ------------------------------------------------------------------
    def save_architecture(self, artifact: ArchitectureArtifact, *, make_active: bool = True) -> None:
        key = (artifact.identity.owner.lower(), artifact.identity.repo.lower())
        with self._lock:
            items = self._architectures.setdefault(key, [])
            items[:] = [a for a in items if a.artifact_id != artifact.artifact_id]
            items.insert(0, artifact.model_copy(deep=True))
            del items[_MAX_VERSIONS:]
            _cap(self._architectures, _MAX_REPOS)

    def get_latest_architecture(
        self,
        owner: str,
        repo: str,
        requested_commit_sha: str | None = None,
    ) -> ArchitectureArtifact | None:
        key = (owner.lower(), repo.lower())
        with self._lock:
            items = self._architectures.get(key, [])
            for a in items:
                if requested_commit_sha is None or a.requested_commit_sha == requested_commit_sha:
                    out = a.model_copy(deep=True)
                    out.from_cache = True
                    return out
            return None

    def list_architecture_artifacts(self, owner: str, repo: str) -> list[ArchitectureArtifact]:
        key = (owner.lower(), repo.lower())
        with self._lock:
            return [a.model_copy(deep=True) for a in self._architectures.get(key, [])]

    # ------------------------------------------------------------------
    # Session Memory: Knowledge Graphs
    # ------------------------------------------------------------------
    def save_knowledge_graph(self, kg: KnowledgeGraph) -> None:
        key = (kg.identity.owner.lower(), kg.identity.repo.lower())
        with self._lock:
            items = self._graphs.setdefault(key, [])
            items[:] = [g for g in items if g.graph_id != kg.graph_id]
            items.insert(0, kg.model_copy(deep=True))
            del items[_MAX_VERSIONS:]
            _cap(self._graphs, _MAX_REPOS)

    def get_latest_knowledge_graph(
        self,
        owner: str,
        repo: str,
        commit_sha: str | None = None,
    ) -> KnowledgeGraph | None:
        key = (owner.lower(), repo.lower())
        with self._lock:
            items = self._graphs.get(key, [])
            for g in items:
                if commit_sha is None or g.commit_sha == commit_sha:
                    return g.model_copy(deep=True)
            return None

    # ------------------------------------------------------------------
    # Session Memory: Screenshot Artifacts
    # ------------------------------------------------------------------
    def save_screenshot_artifact(self, artifact) -> None:
        with self._lock:
            self._screenshots[artifact.artifact_id] = artifact.model_copy(deep=True)
            if getattr(artifact, "cache_key", None):
                self._screenshot_by_key[artifact.cache_key] = artifact.artifact_id
            _cap(self._screenshots, _MAX_SCREENSHOTS)
            for key, aid in list(self._screenshot_by_key.items()):
                if aid not in self._screenshots:
                    self._screenshot_by_key.pop(key, None)

    def get_screenshot_artifact(self, artifact_id: str):
        with self._lock:
            a = self._screenshots.get(artifact_id)
            return a.model_copy(deep=True) if a is not None else None

    def get_screenshot_by_cache_key(self, cache_key: str):
        with self._lock:
            aid = self._screenshot_by_key.get(cache_key)
            if not aid:
                return None
            a = self._screenshots.get(aid)
            return a.model_copy(deep=True) if a is not None else None

    def list_screenshot_artifacts(self, owner: str, repo: str):
        ol, rl = owner.lower(), repo.lower()
        with self._lock:
            return [
                a.model_copy(deep=True)
                for a in self._screenshots.values()
                if a.identity.owner.lower() == ol and a.identity.repo.lower() == rl
            ]

    # ------------------------------------------------------------------
    # Minimal Persistent SQLite: ONLY Finished Generated Videos
    # Active jobs and stages use JSON checkpoints outside SQLite.
    # ------------------------------------------------------------------
    def save_video_job(self, job) -> None:
        ol = job.owner.lower()
        rl = job.repo.lower()
        status = job.status.value
        updated_iso = job.updated_at.isoformat() if job.updated_at else _now_iso()
        created_iso = job.created_at.isoformat() if job.created_at else _now_iso()

        with self._lock:
            existing = self._active_jobs.get(job.job_id)
            locked_by = existing["locked_by"] if existing else None
            if existing is None and status not in _FINISHED_STATUSES and len(self._active_jobs) >= _MAX_PENDING:
                raise ValueError("Too many unfinished jobs. Delete old paused, failed or cancelled jobs before starting another.")
            self._active_jobs[job.job_id] = self._entry(job, locked_by)
            if status not in _FINISHED_STATUSES:
                self._write_checkpoint(job.job_id)

        # Persist to SQLite ONLY once a video is completed
        if status in _FINISHED_STATUSES:
            title = None
            video_path = None
            video_dur = None
            video_size = None
            manifest_path = Path(job.output_dir) / "manifest.json"
            if manifest_path.exists():
                try:
                    m = json.loads(manifest_path.read_text(encoding="utf-8"))
                    title = m.get("title") or m.get("repo")
                    video_dur = m.get("video_duration_seconds")
                    video_size = m.get("video_size_bytes")
                except Exception as exc:
                    logger.warning("Could not read manifest for job %s: %s", job.job_id, type(exc).__name__)
            candidate_mp4 = Path(job.output_dir) / "video" / "final.mp4"
            if candidate_mp4.exists():
                video_path = str(candidate_mp4)
                if video_size is None:
                    video_size = candidate_mp4.stat().st_size
            with self._connect() as conn:
                conn.execute(
                    """
                    INSERT INTO generated_videos
                        (job_id, repository_url, owner, repo, owner_lower, repo_lower,
                         commit_sha, title, status, video_path, video_duration_seconds,
                         video_size_bytes, job_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(job_id) DO UPDATE SET
                        commit_sha = excluded.commit_sha,
                        title = excluded.title,
                        status = excluded.status,
                        video_path = excluded.video_path,
                        video_duration_seconds = excluded.video_duration_seconds,
                        video_size_bytes = excluded.video_size_bytes,
                        job_json = excluded.job_json,
                        updated_at = excluded.updated_at
                    """,
                    (
                        job.job_id,
                        job.repository_url,
                        job.owner,
                        job.repo,
                        ol,
                        rl,
                        job.commit_sha,
                        title,
                        status,
                        video_path,
                        video_dur,
                        video_size,
                        job.model_copy(update={"locked_by": None}).model_dump_json(),
                        created_iso,
                        updated_iso,
                    ),
                )
            with self._lock:
                self._persist_final_stages(job)
                self._checkpoint_path(job.job_id).unlink(missing_ok=True)
                if locked_by is None:
                    self._forget_finished(job.job_id)

    def get_video_job(self, job_id: str):
        from backend.models.video_job import VideoGenerationJob

        with self._lock:
            entry = self._active_jobs.get(job_id)
            if entry is not None:
                return VideoGenerationJob.model_validate_json(entry["json"])
        with self._connect() as conn:
            row = conn.execute(
                "SELECT job_json FROM generated_videos WHERE job_id = ?",
                (job_id,),
            ).fetchone()
        return VideoGenerationJob.model_validate_json(row["job_json"]) if row else None

    def list_video_jobs(
        self,
        limit: int = 50,
        *,
        offset: int = 0,
        owner: str | None = None,
        repo: str | None = None,
        jobs_root: Path | str | None = None,
    ):
        from backend.models.video_job import VideoGenerationJob

        ol = owner.lower() if owner else None
        rl = repo.lower() if repo else None
        merged: dict[str, tuple[str, str]] = {}

        # Persisted finished videos
        sql = "SELECT job_id, updated_at, job_json FROM generated_videos WHERE 1=1"
        params: list[object] = []
        if ol:
            sql += " AND owner_lower = ?"
            params.append(ol)
        if rl:
            sql += " AND repo_lower = ?"
            params.append(rl)
        with self._connect() as conn:
            for r in conn.execute(sql, tuple(params)).fetchall():
                job = VideoGenerationJob.model_validate_json(r["job_json"])
                try:
                    candidate = Path(job.output_dir) / "video" / "final.mp4"
                    try:
                        missing = candidate.stat().st_size == 0 or not candidate.is_file()
                    except FileNotFoundError:
                        missing = True
                    if missing:
                        logger.warning("Removing missing video from library: %s", job.job_id)
                        if jobs_root is not None:
                            root = Path(jobs_root).resolve()
                            expected = root / job.job_id
                            if expected.parent == root and expected.resolve() == expected and Path(job.output_dir).resolve() == expected and expected.is_dir():
                                try:
                                    shutil.rmtree(expected)
                                except OSError as exc:
                                    logger.warning("Could not clean orphaned artifacts %s: %s", job.job_id, type(exc).__name__)
                                    continue
                        conn.execute("DELETE FROM generated_videos WHERE job_id = ?", (job.job_id,))
                        continue
                except OSError as exc:
                    logger.warning("Could not inspect video %s: %s", job.job_id, type(exc).__name__)
                    continue
                merged[str(r["job_id"])] = (str(r["updated_at"]), str(r["job_json"]))

        # Overlay active session jobs
        with self._lock:
            for jid, entry in self._active_jobs.items():
                if entry["status"] in _FINISHED_STATUSES:
                    continue
                if ol and entry["owner_lower"] != ol:
                    continue
                if rl and entry["repo_lower"] != rl:
                    continue
                merged[jid] = (entry["updated_at"], entry["json"])

        ordered = sorted(merged.values(), key=lambda x: x[0], reverse=True)
        sliced = ordered[max(0, offset) : max(0, offset) + max(0, limit)]
        return [VideoGenerationJob.model_validate_json(js) for _, js in sliced]

    def list_queued_video_job_ids(self) -> list[str]:
        with self._lock:
            return [
                jid for jid, e in self._active_jobs.items()
                if e["status"] == "queued" and e["locked_by"] is None
            ]

    def claim_video_job(self, job_id: str, worker_id: str) -> bool:
        with self._lock:
            entry = self._active_jobs.get(job_id)
            if entry is None:
                return False
            if entry["status"] not in {"queued", "paused", "failed"}:
                return False
            if entry["locked_by"] not in (None, worker_id):
                return False
            data = json.loads(entry["json"])
            data["status"] = "running"
            data["locked_by"] = worker_id
            entry["status"] = "running"
            entry["locked_by"] = worker_id
            entry["updated_at"] = _now_iso()
            data["updated_at"] = entry["updated_at"]
            entry["json"] = json.dumps(data)
            self._write_checkpoint(job_id)
            return True

    def requeue_video_job(self, job_id: str, *, require_preview: bool = False, approve_diagram: bool = False) -> bool:
        with self._lock:
            entry = self._active_jobs.get(job_id)
            if entry is None or entry["status"] not in {"paused", "failed"} or entry["locked_by"] is not None:
                return False
            data = json.loads(entry["json"])
            data["status"] = "queued"
            data["locked_by"] = None
            if require_preview:
                data.setdefault("request", {})["review_diagram"] = True
            if approve_diagram:
                data["diagram_preview_approved"] = True
            entry["status"] = "queued"
            entry["updated_at"] = _now_iso()
            data["updated_at"] = entry["updated_at"]
            entry["json"] = json.dumps(data)
            self._write_checkpoint(job_id)
            return True

    def release_video_job_lock(self, job_id: str, worker_id: str) -> None:
        with self._lock:
            entry = self._active_jobs.get(job_id)
            if entry and entry["locked_by"] == worker_id:
                entry["locked_by"] = None
                data = json.loads(entry["json"])
                data["locked_by"] = None
                entry["json"] = json.dumps(data)
                if entry["status"] in _FINISHED_STATUSES:
                    with self._connect() as conn:
                        conn.execute(
                            "UPDATE generated_videos SET job_json = ? WHERE job_id = ?",
                            (entry["json"], job_id),
                        )
                    self._forget_finished(job_id)
                else:
                    self._write_checkpoint(job_id)

    def save_job_stage(self, stage_res) -> None:
        with self._lock:
            bucket = self._job_stages.setdefault(stage_res.job_id, {})
            bucket[stage_res.stage.value] = stage_res.model_copy(deep=True)
            self._write_checkpoint(stage_res.job_id)

    def get_job_stages(self, job_id: str):
        from backend.models.video_job import STAGE_ORDER

        order_map = {s.value: i for i, s in enumerate(STAGE_ORDER)}
        with self._lock:
            items = [v.model_copy(deep=True) for v in self._job_stages.get(job_id, {}).values()]
        if not items:
            from backend.models.video_job import StageExecutionResult
            job = self.get_video_job(job_id)
            if job and job.status.value in _FINISHED_STATUSES:
                path = Path(job.output_dir) / "stages.json"
                try:
                    if path.is_file():
                        items = [StageExecutionResult.model_validate(x) for x in json.loads(path.read_text(encoding="utf-8"))]
                except (OSError, ValueError) as exc:
                    logger.warning("Could not read finished job stages %s: %s", job_id, type(exc).__name__)
        items.sort(key=lambda s: order_map.get(s.stage.value, 999))
        return items

    def mark_interrupted_jobs_paused(self) -> int:
        from backend.models.video_job import StageStatus
        with self._lock:
            count = 0
            for job_id, entry in self._active_jobs.items():
                if entry["status"] == "running":
                    data = json.loads(entry["json"])
                    data["status"] = "paused"
                    data["locked_by"] = None
                    entry["status"] = "paused"
                    entry["locked_by"] = None
                    entry["updated_at"] = _now_iso()
                    data["updated_at"] = entry["updated_at"]
                    entry["json"] = json.dumps(data)
                    count += 1
                if entry["status"] == "paused":
                    for stage in self._job_stages.get(job_id, {}).values():
                        if stage.status == StageStatus.RUNNING:
                            stage.status = StageStatus.PENDING
                            stage.completed_at = None
                    self._write_checkpoint(job_id)
            return count

    def delete_video_job(self, job_id: str, jobs_root: Path | str) -> bool:
        """Delete an idle job and its own artifacts, never an arbitrary path."""
        with self._lock:
            job = self.get_video_job(job_id)
            if job is None:
                return False
            entry = self._active_jobs.get(job_id)
            if job.status.value in {"queued", "running"} or (entry and entry["locked_by"]):
                raise ValueError("Cancel running generation before deleting the job.")
            self._checkpoint_path(job_id)
            root = Path(jobs_root).resolve()
            expected = root / job_id
            if not job.output_dir or Path(job.output_dir).resolve() != expected or expected.resolve() != expected or expected.parent != root:
                raise ValueError("The job output is outside the configured jobs folder.")
            if expected.is_dir():
                shutil.rmtree(expected)
            self._checkpoint_path(job_id).unlink(missing_ok=True)
            self._active_jobs.pop(job_id, None)
            self._job_stages.pop(job_id, None)
            with self._connect() as conn:
                conn.execute("DELETE FROM generated_videos WHERE job_id = ?", (job_id,))
            return True

    # ------------------------------------------------------------------
    # Session Memory: LLM Quota Usage & Validated Response Cache
    # ------------------------------------------------------------------
    def get_quota_usage(
        self,
        *,
        provider: str,
        model: str,
        window_type: str,
        window_key: str,
    ) -> tuple[int, int]:
        with self._lock:
            v = self._quota.get((provider, model, window_type, window_key))
            return (v[0], v[1]) if v else (0, 0)

    def quota_usage_windows(
        self,
        *,
        provider: str,
        model: str,
        minute_key: str,
        previous_minute_key: str,
        day_key: str,
        aggregate_provider: bool = False,
    ) -> tuple[int, int, int, int]:
        with self._lock:
            mr = mt = dr = dt = 0
            for (p, m, wt, wk), (rc, tc) in self._quota.items():
                if p != provider or (not aggregate_provider and m != model):
                    continue
                if wt == "minute" and wk in (minute_key, previous_minute_key):
                    mr += rc
                    mt += tc
                elif wt == "day" and wk == day_key:
                    dr += rc
                    dt += tc
            return mr, mt, dr, dt

    def reserve_quota_atomic(
        self,
        *,
        provider: str,
        model: str,
        minute_key: str,
        previous_minute_key: str,
        day_key: str,
        estimated_tokens: int,
        max_rpm: int,
        max_tpm: int,
        max_rpd: int | None,
        max_tpd: int | None,
        aggregate_provider: bool = False,
    ) -> tuple[bool, str | None]:
        tokens = max(0, estimated_tokens)
        with self._lock:
            for key in list(self._quota):
                if (key[2] == "minute" and key[3] < previous_minute_key) or (key[2] == "day" and key[3] < day_key):
                    self._quota.pop(key, None)
            req, tok, dr, dt = self.quota_usage_windows(
                provider=provider,
                model=model,
                minute_key=minute_key,
                previous_minute_key=previous_minute_key,
                day_key=day_key,
                aggregate_provider=aggregate_provider,
            )
            if req >= max_rpm:
                return False, "Provider RPM limit reached."
            if tok + tokens > max_tpm:
                return False, "Provider TPM limit reached."
            if max_rpd is not None and dr >= max_rpd:
                return False, "Provider RPD limit reached."
            if max_tpd is not None and dt + tokens > max_tpd:
                return False, "Provider TPD limit reached."
            for wt, wk in (("day", day_key), ("minute", minute_key)):
                k = (provider, model, wt, wk)
                cur = self._quota.setdefault(k, [0, 0])
                cur[0] += 1
                cur[1] += tokens
            return True, None

    def increment_quota_usage(
        self,
        *,
        provider: str,
        model: str,
        window_type: str,
        window_key: str,
        requests_delta: int = 0,
        tokens_delta: int = 0,
    ) -> None:
        with self._lock:
            k = (provider, model, window_type, window_key)
            cur = self._quota.setdefault(k, [0, 0])
            cur[0] = max(0, cur[0] + requests_delta)
            cur[1] = max(0, cur[1] + tokens_delta)

    def get_cached_llm_response(self, cache_key: str) -> str | None:
        with self._lock:
            entry = self._llm_cache.get(cache_key)
            if entry is None:
                return None
            entry["hit_count"] += 1
            entry["last_hit_at"] = _now_iso()
            return entry["response_json"]

    def save_cached_llm_response(
        self,
        *,
        cache_key: str,
        repository_id: str,
        commit_sha: str,
        provider: str,
        model: str,
        task_type: str,
        prompt_version: str,
        input_hash: str,
        schema_version: str,
        response_json: str,
    ) -> None:
        with self._lock:
            self._llm_cache[cache_key] = {
                "response_json": response_json,
                "created_at": _now_iso(),
                "last_hit_at": None,
                "hit_count": 0,
            }

    def prune_llm_response_cache(
        self,
        *,
        max_entries: int = 500,
        max_age_days: int = 30,
        preserve_keys: set[str] | None = None,
    ) -> int:
        cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
        keep = set(preserve_keys or ())
        with self._lock:
            ordered = sorted(
                self._llm_cache.items(),
                key=lambda kv: kv[1]["last_hit_at"] or kv[1]["created_at"],
                reverse=True,
            )
            to_delete: list[str] = []
            retained = 0
            for ck, meta in ordered:
                if ck in keep:
                    retained += 1
                    continue
                if meta["created_at"] < cutoff_iso or retained >= max_entries:
                    to_delete.append(ck)
                else:
                    retained += 1
            for ck in to_delete:
                del self._llm_cache[ck]
            return len(to_delete)
