import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { AlertTriangle, CheckCircle2, Circle, Play, RefreshCw, XCircle } from 'lucide-react';
import { api, JobProgress } from '../api/client';

const STAGE_LABELS: Record<string, string> = {
  repository_ingestion: 'Repository ingestion',
  repository_intelligence: 'Architecture & knowledge graph',
  evidence_retrieval: 'Targeted source evidence retrieval',
  educational_planning: 'Educational narrative planning',
  chapter_generation: 'Chapter-level scriptwriting',
  quality_evaluation: 'Quality evaluation & grounding',
  audio_synthesis: 'Edge TTS narration synthesis',
  timeline_compilation: 'Timeline & subtitle compilation',
  composition_generation: 'Dynamic scene composition',
  hyperframes_rendering: 'HyperFrames video rendering',
  final_verification: 'Final MP4 verification',
};

export function JobProgressPage() {
  const { jobId = '' } = useParams();
  const [progress, setProgress] = useState<JobProgress | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let timer: number | undefined;
    let active = true;

    async function load() {
      try {
        const p = await api.getProgress(jobId);
        if (!active) return;
        setProgress(p);
        setError(null);
        if (p.status === 'queued' || p.status === 'running') {
          timer = window.setTimeout(load, 2500);
        }
      } catch (err) {
        if (!active) return;
        setError(err instanceof Error ? err.message : 'Unable to load job progress.');
      }
    }
    load();
    return () => {
      active = false;
      if (timer) window.clearTimeout(timer);
    };
  }, [jobId]);

  async function onCancel() {
    setBusy(true);
    try {
      await api.cancelJob(jobId);
      setProgress(await api.getProgress(jobId));
    } finally {
      setBusy(false);
    }
  }

  async function onResume() {
    setBusy(true);
    try {
      await api.resumeJob(jobId);
      setProgress(await api.getProgress(jobId));
    } finally {
      setBusy(false);
    }
  }

  if (error) {
    return (
      <div className="container">
        <div className="alert alert-error">{error}</div>
        <Link to="/library" className="btn">Back to library</Link>
      </div>
    );
  }
  if (!progress) {
    return (
      <div className="container">
        <div className="card-soft">Loading job status…</div>
      </div>
    );
  }

  const isDone = progress.status === 'completed' || progress.status === 'completed_with_warnings';
  const canResume = progress.status === 'failed' || progress.status === 'paused' || progress.status === 'cancelled';
  const canCancel = progress.status === 'queued' || progress.status === 'running';

  return (
    <div className="container" style={{ maxWidth: 860 }}>
      <div className="card" style={{ marginBottom: 24 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12 }}>
          <div>
            <span className="badge badge-teal mono">{progress.job_id}</span>
            <h1 style={{ margin: '10px 0 4px' }}>Generation pipeline</h1>
            <p style={{ margin: 0, color: 'var(--rs-ink-soft)' }}>
              {progress.completed_stages} of {progress.total_stages} stages complete · Status: <strong>{progress.status}</strong>
            </p>
          </div>
          <div style={{ display: 'flex', gap: 10 }}>
            {isDone && (
              <Link to={`/videos/${jobId}`} className="btn btn-primary">
                <Play size={16} /> Open video
              </Link>
            )}
            {canResume && (
              <button type="button" className="btn btn-primary" disabled={busy} onClick={onResume}>
                <RefreshCw size={16} /> Resume job
              </button>
            )}
            {canCancel && (
              <button type="button" className="btn btn-danger" disabled={busy} onClick={onCancel}>
                <XCircle size={16} /> Cancel
              </button>
            )}
          </div>
        </div>

        {progress.error && (
          <div role="alert" className="alert alert-error">
            <strong>{progress.error.stage}:</strong> {progress.error.message}
          </div>
        )}

        {progress.warnings.length > 0 && (
          <div className="alert alert-warn">
            <strong><AlertTriangle size={14} style={{ verticalAlign: 'middle' }} /> Quality / pipeline warnings:</strong>
            <ul style={{ margin: '6px 0 0', paddingLeft: 20 }}>
              {progress.warnings.slice(0, 6).map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      <div>
        {progress.stages.map((st) => {
          const isRunning = st.status === 'running';
          const isOk = st.status === 'completed' || st.status === 'completed_with_warnings';
          const isFail = st.status === 'failed';
          const dur = typeof st.metrics?.duration_seconds === 'number' ? `${st.metrics.duration_seconds.toFixed(2)}s` : '';
          return (
            <div key={st.stage} className={`stage-row ${st.status}`}>
              <div>
                {isRunning && <div className="spinner" aria-label="Running" />}
                {isOk && <CheckCircle2 size={20} color="var(--rs-success)" />}
                {isFail && <XCircle size={20} color="var(--rs-danger)" />}
                {!isRunning && !isOk && !isFail && <Circle size={18} color="var(--rs-border-soft)" />}
              </div>
              <div>
                <div style={{ fontWeight: 700 }}>{STAGE_LABELS[st.stage] || st.stage}</div>
                <div style={{ fontSize: '0.82rem', color: 'var(--rs-ink-soft)' }}>
                  {isRunning ? 'In progress (indeterminate)…' : st.status}
                  {st.error ? ` — ${st.error}` : ''}
                </div>
              </div>
              <div className="mono" style={{ fontSize: '0.82rem', color: 'var(--rs-ink-soft)' }}>
                {dur}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
