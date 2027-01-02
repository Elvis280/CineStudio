/**
 * Typed API client connected directly to the real RepoSketch FastAPI backend.
 */

export interface CredentialStatus {
  mode: 'server' | 'byok';
  groq_configured: boolean;
  gemini_configured: boolean;
  github_configured: boolean;
  gemini_tts_enabled: boolean;
  storage: 'memory' | 'environment';
  free_only_mode: boolean;
}
export type NarrationLanguage = 'english' | 'hinglish';
export interface NarrationOptions {
  languages: Array<{ id:NarrationLanguage;label:string;default_voice:string;voices:Array<{id:string;label:string}> }>;
}
const jobPath=(id:string,suffix='')=>`/api/videos/jobs/${encodeURIComponent(id)}${suffix}`;
export type JobStatus =
  | 'queued'
  | 'running'
  | 'paused'
  | 'completed'
  | 'completed_with_warnings'
  | 'failed'
  | 'cancelled';

export interface GenerationError {
  stage: string;
  error_type: string;
  message: string;
  hint?: string | null;
  retryable?: boolean;
}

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
  narration_language?: NarrationLanguage;
  status: JobStatus;
  current_stage: string | null;
  warnings: string[];
  error: GenerationError | null;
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
  active_stage_elapsed_seconds?: number | null;
  render_progress?: {
    phase: string;
    percent: number;
    frames_done?: number | null;
    frames_total?: number | null;
    estimated_capture_seconds_remaining?: number | null;
  } | null;
  diagram_url?: string | null;
  diagram_preview_url?: string | null;
  stages: StageResult[];
  warnings: string[];
  error: GenerationError | null;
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

export class ApiError extends Error {
  constructor(message: string, public status: number, public retryAfterSeconds?: number) {
    super(message);
    this.name = 'ApiError';
  }
  get retryable() { return this.status === 0 || this.status === 408 || this.status === 429 || this.status >= 500; }
}

export async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;
  const abort = () => controller.abort();
  if (init?.signal?.aborted) abort();
  else init?.signal?.addEventListener('abort', abort, { once: true });
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, 20000);
  try {
    const res = await fetch(url, { ...init, signal: controller.signal });
    if (!res.ok) {
      if (res.status === 401 && typeof window !== 'undefined') window.dispatchEvent(new Event('reposketch-auth-required'));
      let detail = res.status === 429 ? 'The service is rate limiting requests. Wait and retry.'
        : res.status >= 500 ? 'The backend or an upstream service is temporarily unavailable. Retry shortly.'
        : res.status === 404 ? 'This resource could not be found.'
        : res.status === 403 ? 'Access denied. Check your workspace or repository permissions.'
        : `Request failed (HTTP ${res.status}).`;
      try {
        const body = await res.json();
        if (Array.isArray(body?.detail)) detail = body.detail.map((e: {loc?: Array<string|number>; msg?: string}) =>
          `${e.loc?.slice(1).join('.') || 'Input'}: ${e.msg || 'Invalid input'}`).join('; ');
        else if (typeof body?.detail === 'string' && body.detail.trim()) detail = body.detail;
      } catch { /* Keep the safe HTTP fallback for HTML/proxy errors. */ }
      const rawRetry = res.headers.get('Retry-After');
      const seconds = rawRetry ? Number(rawRetry) : NaN;
      throw new ApiError(detail, res.status, Number.isFinite(seconds) && seconds > 0 ? seconds : undefined);
    }
    try {
      return (await res.json()) as T;
    } catch {
      if (controller.signal.aborted) throw new Error('Aborted');
      throw new ApiError('The backend returned an invalid response. Refresh or restart RepoSketch and retry.', 502);
    }
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (init?.signal?.aborted) throw new DOMException('Request cancelled', 'AbortError');
    throw new ApiError(timedOut
      ? 'The backend took too long to respond. Check the Library before starting another job.'
      : 'Cannot reach RepoSketch. Check that the local backend is running and retry.', 0);
  } finally {
    clearTimeout(timer);
    init?.signal?.removeEventListener('abort', abort);
  }
}

export const api = {
  credentialStatus:()=>requestJson<CredentialStatus>('/api/system/credentials'),
  configureCredentials:(payload:{groq_api_key?:string;gemini_api_key?:string;github_token?:string;free_tier_confirmed?:boolean})=>
    requestJson<CredentialStatus>('/api/system/credentials',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}),
  clearCredentials:()=>requestJson<CredentialStatus>('/api/system/credentials',{method:'DELETE'}),
  narrationOptions:()=>requestJson<NarrationOptions>('/api/system/narration-options'),
  listJobs: (signal?: AbortSignal) => requestJson<VideoJobSummary[]>('/api/videos/jobs', {signal}),
  getProgress: (jobId: string, signal?: AbortSignal) => requestJson<JobProgress>(jobPath(jobId, '/progress'), {signal}),
  getDetails: (jobId: string, signal?: AbortSignal) => requestJson<JobDetails>(jobPath(jobId, '/details'), {signal}),
  createJob: (payload: {
    repository_url: string;
    video_type?: string;
    voice?: string;
    narration_language?:NarrationLanguage;
    review_diagram?:boolean;
  }) =>
    requestJson<VideoJobSummary>('/api/videos/jobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  deleteJob: (jobId: string) => requestJson<{deleted: boolean}>(jobPath(jobId), {method: "DELETE"}),
  cancelJob: (jobId: string) =>
    requestJson<VideoJobSummary>(jobPath(jobId, '/cancel'), { method: 'POST' }),
  checkDiagram: (jobId: string, signal?: AbortSignal) =>
    requestJson<{available: boolean}>(jobPath(jobId, '/diagram/check'), { method: 'POST', signal }),
  resumeJob: (jobId: string) =>
    requestJson<VideoJobSummary>(jobPath(jobId, '/resume'), { method: 'POST' }),
  videoUrl: (jobId: string) => jobPath(jobId, '/video'),
  captionsUrl: (jobId: string) => jobPath(jobId, '/captions'),
  thumbnailUrl: (jobId: string) => jobPath(jobId, '/thumbnail'),
};
