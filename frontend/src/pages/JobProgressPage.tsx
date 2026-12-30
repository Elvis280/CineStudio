import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { CheckCircle2, Circle, Play, RefreshCw, Trash2, XCircle } from 'lucide-react';
import { api, ApiError, JobProgress } from '../api/client';
import { DiagramReviewPanel } from '../components/DiagramReviewPanel';
import { GenerationProgress } from '../components/GenerationProgress';

const STAGE_LABELS: Record<string, string> = {
  repository_ingestion: 'Repository ingestion',
  repository_intelligence: 'Architecture & knowledge graph',
  evidence_retrieval: 'Read relevant source files',
  educational_planning: 'Plan the explanation',
  chapter_generation: 'Write chapters',
  quality_evaluation: 'Check accuracy',
  audio_synthesis: 'Generate narration',
  timeline_compilation: 'Sync captions and scenes',
  composition_generation: 'Animate scenes',
  hyperframes_rendering: 'Render video',
  final_verification: 'Verify MP4',
};

export function JobProgressPage() {
  const { jobId = '' } = useParams();
  const navigate = useNavigate();
  const [progress, setProgress] = useState<JobProgress | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [retry,setRetry]=useState(0);
  const [autoRetrying,setAutoRetrying]=useState(false);
  const [checking,setChecking]=useState(false);
  const [diagramNotice,setDiagramNotice]=useState('');
  const waitingForDiagram = progress?.status === 'paused' && progress.error?.error_type === 'DiagramRequired';
  const diagramReady = progress?.status === 'paused' && progress.error?.error_type === 'DiagramReady';
  function startChecking() {
    setActionError(null);
    setDiagramNotice('Checking for a saved diagram for up to one minute.');
    setChecking(true);
  }

  function stopChecking() {
    setChecking(false);
    setDiagramNotice('Checking stopped. You can check again whenever the diagram is ready.');
  }

  useEffect(() => {
    if (!checking || !waitingForDiagram) return;
    const controller = new AbortController();
    let timer: number | undefined;
    const deadline = window.setTimeout(() => {
      controller.abort();
      setChecking(false);
      setDiagramNotice('The diagram is not ready yet. Generate it in GitDiagram, then check again.');
    }, 60000);
    async function check() {
      try {
        const result = await api.checkDiagram(jobId, controller.signal);
        if (controller.signal.aborted) return;
        if (result.available) {
          await api.resumeJob(jobId);
          if (!controller.signal.aborted) {
            setChecking(false);
            setDiagramNotice('');
            setRetry(v=>v+1);
          }
          return;
        }
      } catch (err) {
        if (controller.signal.aborted) return;
        if (!(err instanceof ApiError) || err.status !== 503) {
          setChecking(false);
          setDiagramNotice(err instanceof Error ? err.message : 'Could not check GitDiagram.');
          return;
        }
      }
      if (!controller.signal.aborted) timer = window.setTimeout(check, 5000);
    }
    void check();
    return () => {
      controller.abort();
      window.clearTimeout(deadline);
      window.clearTimeout(timer);
    };
  }, [checking,waitingForDiagram,jobId]);

  useEffect(() => {
    setProgress(null); setError(null); setActionError(null); setChecking(false); setDiagramNotice('');
  }, [jobId]);

  useEffect(() => {
    let timer: number | undefined;
    let active = true;
    const controller = new AbortController();

    async function load() {
      try {
        const p = await api.getProgress(jobId, controller.signal);
        if (!active) return;
        if (!p || p.job_id !== jobId || !Array.isArray(p.stages) || !Array.isArray(p.warnings))
          throw new ApiError('The backend returned an invalid job status.', 502);
        setProgress(p);
        setError(null); setAutoRetrying(false);
        if (p.status === 'queued' || p.status === 'running') {
          timer = window.setTimeout(load, 2500);
        }
      } catch (err) {
        if (!active) return;
        setError(err instanceof Error ? err.message : 'Unable to load job progress.');
        const canRetry = !(err instanceof ApiError) || err.retryable;
        setAutoRetrying(canRetry);
        if (canRetry) timer = window.setTimeout(load, Math.max(5000, (err instanceof ApiError ? err.retryAfterSeconds ?? 0 : 0)*1000));
      }
    }
    load();
    return () => {
      active = false; controller.abort();
      if (timer) window.clearTimeout(timer);
    };
  }, [jobId,retry]);

  async function onCancel() {
    setBusy(true);
    setActionError(null);
    try {
      await api.cancelJob(jobId);
      setProgress(await api.getProgress(jobId));
    } catch(e){setActionError(e instanceof Error?e.message:'Job action failed.')}
    finally {
      setBusy(false); setRetry(v=>v+1);
    }
  }

  async function onResume() {
    setBusy(true);
    setActionError(null);
    try {
      await api.resumeJob(jobId);
    } catch(e){setActionError(e instanceof Error?e.message:'Resume failed.')}
    finally {
      setBusy(false); setRetry(v=>v+1);
    }
  }

  async function onDelete() {
    if (!window.confirm('Delete this job and its generated files?')) return;
    setBusy(true);
    setActionError(null);
    try {
      await api.deleteJob(jobId);
      navigate('/library');
    } catch (e) {
      setActionError(e instanceof Error ? e.message : 'Could not delete job.');
      setBusy(false);
    }
  }

  if (error && !progress) {
    return (
      <div className="container">
        <div className="alert alert-error">{error}</div>
        <button className="btn" onClick={()=>{setError(null);setRetry(v=>v+1)}}>Retry</button> <Link to="/library" className="btn">Back to library</Link>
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
  const canResume = !waitingForDiagram && !diagramReady && (progress.status === 'failed' || progress.status === 'paused') && progress.error?.retryable !== false;
  const canCancel = progress.status === 'queued' || progress.status === 'running' || waitingForDiagram || diagramReady;
  const canDelete = progress.status !== 'queued' && progress.status !== 'running';

  return (
    <div className="container" style={{ maxWidth: diagramReady ? 1180 : 860 }}>
      <div className="card" style={{ marginBottom: 24 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12 }}>
          <div>
            <h1 style={{ margin: '10px 0 4px' }}>{waitingForDiagram ? 'Prepare diagram' : diagramReady ? 'Review diagram' : isDone ? 'Video ready' : 'Video generation'}</h1>
            <p style={{ margin: 0, color: 'var(--rs-ink-soft)' }}>
              {progress.completed_stages} of {progress.total_stages} stages complete · Status: <strong>{isDone ? 'completed' : progress.status}</strong>
            </p>
          </div>
          <div style={{ display: 'flex', gap: 10 }}>
            {isDone && (
              <Link to={`/videos/${jobId}`} className="btn btn-primary">
                <Play size={16} /> Open video
              </Link>
            )}
            {canResume && (
              <button type="button" className="btn btn-primary" disabled={busy || !!error} onClick={()=>void onResume()}>
                <RefreshCw size={16} /> Resume job
              </button>
            )}
            {canCancel && (
              <button type="button" className="btn btn-danger" disabled={busy || checking || !!error} onClick={onCancel}>
                <XCircle size={16} /> Cancel
              </button>
            )}
            {canDelete && (
              <button type="button" className="btn btn-danger" disabled={busy || checking || !!error} onClick={()=>void onDelete()}>
                <Trash2 size={16} /> Delete
              </button>
            )}
          </div>
        </div>

        <GenerationProgress progress={progress} stale={!!error} />

        {error && <div role="alert" className="alert alert-warn">
          {error} Showing last known status. {autoRetrying ? 'Reconnecting automatically.' : 'Retry the connection or return to the library.'}
          <button className="btn" onClick={()=>setRetry(v=>v+1)}>Retry connection</button>
        </div>}
        {actionError && <div role="alert" className="alert alert-error">{actionError}</div>}
        {progress.status === 'paused' && !progress.error && <div className="alert alert-warn">
          Generation was interrupted. Resume to continue from saved checkpoints.
        </div>}
        {(waitingForDiagram || diagramReady) && (
          <DiagramReviewPanel
            key={jobId + ':' + progress.error?.error_type}
            progress={progress}
            busy={busy || !!error}
            checking={checking}
            notice={diagramNotice}
            onCheck={startChecking}
            onStop={stopChecking}
            onContinue={onResume}
          />
        )}
        {progress.error && !waitingForDiagram && !diagramReady && (
          <div role="alert" className="alert alert-error">
            <strong>{STAGE_LABELS[progress.error.stage] || progress.error.stage}:</strong> {progress.error.message}
            {progress.error.hint && <p style={{margin:'8px 0 0'}}>{progress.error.hint}</p>}
            {['ProviderConfiguration','AudioConfiguration','ProviderUnavailable'].includes(progress.error.error_type) && <Link className="btn" to="/settings">Open Settings</Link>}
            {progress.error.retryable === false && <Link className="btn" to="/generate">New video</Link>}
          </div>
        )}
      </div>

      <details open={!waitingForDiagram && !diagramReady}>
        <summary className="pipeline-summary">Generation steps ({progress.completed_stages}/{progress.total_stages})</summary>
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
                  {isRunning ? 'In progress (indeterminate)…' : isOk ? 'completed' : st.status}
                  {st.error ? ` — ${st.error}` : ''}
                </div>
              </div>
              <div className="mono" style={{ fontSize: '0.82rem', color: 'var(--rs-ink-soft)' }}>
                {dur}
              </div>
            </div>
          );
        })}
      </details>
    </div>
  );
}
