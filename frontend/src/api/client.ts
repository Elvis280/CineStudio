/**
 * Typed API client connected directly to the real RepoSketch FastAPI backend.
 */

export type JobStatus =
  | 'queued'
  | 'running'
  | 'paused'
  | 'completed'
  | 'completed_with_warnings'
  | 'failed'
  | 'cancelled';

export interface VideoJobSummary {
  job_id: string;
  repository_url: string;
  owner: string;
  repo: string;
  commit_sha: string | null;
  video_type?: string;
  component_id?: string | null;
  component_name?: string | null;
  parent_job_id?: string | null;
  character_style: string;
  voice: string;
  status: JobStatus;
  current_stage: string | null;
  warnings: string[];
  error: { stage: string; error_type: string; message: string } | null;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
  title?: string;
  video_duration_seconds?: number;
  video_size_bytes?: number;
  chapter_count?: number;
  narration_word_count?: number;
  has_thumbnail?: boolean;
  has_video?: boolean;
  quality_warnings_count?: number;
}

export interface StageResult {
  job_id: string;
  stage: string;
  status: string;
  attempt_count: number;
  started_at: string | null;
  completed_at: string | null;
  warnings: string[];
  error: string | null;
  metrics: Record<string, unknown>;
}

export interface JobProgress {
  job_id: string;
  status: JobStatus;
  current_stage: string | null;
  completed_stages: number;
  total_stages: number;
  percent_complete: number;
  stages: StageResult[];
  warnings: string[];
  error: { stage: string; error_type: string; message: string } | null;
}

export interface ChapterItem {
  chapter_id: string;
  order: number;
  title: string;
  learning_objective: string;
  template: string;
  start_seconds: number;
  duration_seconds: number;
  narration: string[];
  evidence_ids: string[];
}

export interface ArchitectureComponent {
  id: string;
  name: string;
  group?: string;
  description?: string;
  source_references?: Array<{ path: string; validated?: boolean; match_type?: string }>;
}

export interface JobDetails {
  job: VideoJobSummary;
  title: string;
  summary: string;
  manifest: Record<string, unknown>;
  chapters: ChapterItem[];
  quality: {
    before_revision?: Record<string, unknown>;
    after_revision?: {
      narration_word_count?: number;
      evidence_coverage_ratio?: number;
      critical_count?: number;
      warning_count?: number;
      issues?: Array<{ severity: string; category: string; message: string; suggested_action?: string }>;
    };
  };
  provider_usage: {
    provider_used?: string;
    model_used?: string;
    summary?: { total_requests?: number; total_tokens?: number; input_tokens?: number; output_tokens?: number };
  };
  evidence: {
    commit_sha?: string;
    excerpts?: Array<{
      evidence_id: string;
      file_path: string;
      commit_sha: string;
      symbol?: string;
      start_line: number;
      end_line: number;
      content: string;
      verified?: boolean;
    }>;
  };
  architecture: {
    provider_name?: string;
    version_status?: string;
    mermaid_source?: string;
    explanation?: string;
    components?: ArchitectureComponent[];
    connections?: Array<{ source_component_id: string; target_component_id: string; label?: string }>;
  } | null;
  has_captions: boolean;
  has_video: boolean;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, init);
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    try {
      const body = await res.json();
      if (body?.detail) detail = String(body.detail);
    } catch {
      // keep status text
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export const api = {
  listJobs: () => requestJson<VideoJobSummary[]>('/api/videos/jobs'),
  getJob: (jobId: string) => requestJson<VideoJobSummary>(`/api/videos/jobs/${encodeURIComponent(jobId)}`),
  getProgress: (jobId: string) => requestJson<JobProgress>(`/api/videos/jobs/${encodeURIComponent(jobId)}/progress`),
  getDetails: (jobId: string) => requestJson<JobDetails>(`/api/videos/jobs/${encodeURIComponent(jobId)}/details`),
  createJob: (payload: {
    repository_url: string;
    video_type?: string;
    commit_sha?: string;
    component_id?: string;
    parent_job_id?: string;
    character_style?: string;
    voice?: string;
    strict_quality?: boolean;
  }) =>
    requestJson<VideoJobSummary>('/api/videos/jobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  listRepoVideos: (owner: string, repo: string) =>
    requestJson<{ owner: string; repo: string; overviews: VideoJobSummary[]; deep_dives: VideoJobSummary[] }>(
      `/api/videos/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/videos`
    ),
  cancelJob: (jobId: string) =>
    requestJson<VideoJobSummary>(`/api/videos/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' }),
  resumeJob: (jobId: string) =>
    requestJson<VideoJobSummary>(`/api/videos/jobs/${encodeURIComponent(jobId)}/resume`, { method: 'POST' }),
  videoUrl: (jobId: string) => `/api/videos/jobs/${encodeURIComponent(jobId)}/video`,
  captionsUrl: (jobId: string) => `/api/videos/jobs/${encodeURIComponent(jobId)}/captions`,
  thumbnailUrl: (jobId: string) => `/api/videos/jobs/${encodeURIComponent(jobId)}/thumbnail`,
};
