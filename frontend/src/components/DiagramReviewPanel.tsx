import { useState } from 'react';
import { ExternalLink, Play } from 'lucide-react';
import { JobProgress } from '../api/client';

interface Props {
  progress: JobProgress;
  busy: boolean;
  checking: boolean;
  notice: string;
  onCheck: () => void;
  onStop: () => void;
  onContinue: () => Promise<void>;
}

export function DiagramReviewPanel({ progress, busy, checking, notice, onCheck, onStop, onContinue }: Props) {
  const [previewState, setPreviewState] = useState<'loading' | 'ready' | 'error'>('loading');
  const [retry, setRetry] = useState(0);

  if (progress.error?.error_type === 'DiagramRequired') {
    return (
      <section className="card-soft diagram-panel">
        <h2>Generate the architecture diagram</h2>
        <p>There is no saved GitDiagram yet. Generate it in GitDiagram, then check for the saved diagram.</p>
        <div className="diagram-actions">
          {progress.diagram_url && (
            <a className="btn btn-primary" href={progress.diagram_url} target="_blank" rel="noopener noreferrer"
              onClick={onCheck}>Generate Diagram <ExternalLink size={16} /></a>
          )}
          {checking
            ? <button className="btn" type="button" onClick={onStop}>Stop checking</button>
            : <button className="btn" type="button" disabled={busy} onClick={onCheck}>Check saved diagram</button>}
        </div>
        <p className="diagram-hint">GitDiagram opens in a new tab. Its saved diagram will appear here for review. Use its free option.</p>
        {notice && <p role="status">{notice}</p>}
      </section>
    );
  }

  const previewUrl = progress.diagram_preview_url;
  return (
    <section className="card-soft diagram-panel">
      <h2>GitDiagram architecture</h2>
      <p>{previewUrl ? 'Fetched from GitDiagram. RepoSketch redraws the same components and connections for the animated video.' : 'The required GitDiagram preview is missing. Start a new job.'}</p>
      {previewUrl && (
        <>
          <img
            key={retry}
            className="diagram-preview"
            src={previewUrl + '?retry=' + retry}
            alt="Repository architecture diagram"
            onLoad={() => setPreviewState('ready')}
            onError={() => setPreviewState('error')}
          />
          {previewState === 'error' && (
            <div role="alert" className="alert alert-error">
              Could not load the preview. <button className="btn" onClick={() => {
                setPreviewState('loading');
                setRetry(value => value + 1);
              }}>Retry preview</button>
            </div>
          )}
        </>
      )}
      <div className="diagram-actions">
        <button className="btn btn-primary" disabled={busy || !previewUrl || previewState !== 'ready'}
          onClick={() => void onContinue()}>
          <Play size={16} /> Generate Video
        </button>
        {progress.diagram_url && <a className="btn" href={progress.diagram_url} target="_blank" rel="noopener noreferrer">View original on GitDiagram <ExternalLink size={16} /></a>}
        {previewUrl && previewState === 'ready' && (
          <a className="btn" href={previewUrl} target="_blank" rel="noopener noreferrer">Open full-size diagram</a>
        )}
      </div>
    </section>
  );
}
