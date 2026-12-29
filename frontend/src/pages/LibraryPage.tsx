import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, Play, Search } from 'lucide-react';
import { api, VideoJobSummary } from '../api/client';
import { formatDate, formatDuration } from '../utils/validation';

export function LibraryPage() {
  const [jobs, setJobs] = useState<VideoJobSummary[]>([]);
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<'all' | 'completed' | 'active' | 'failed'>('all');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.listJobs()
      .then(setJobs)
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load library.'));
  }, []);

  const filtered = jobs.filter((j) => {
    const q = query.trim().toLowerCase();
    const matchesQuery =
      !q || `${j.owner}/${j.repo}`.toLowerCase().includes(q) || (j.title || '').toLowerCase().includes(q);
    if (!matchesQuery) return false;
    if (filter === 'completed') return j.status === 'completed' || j.status === 'completed_with_warnings';
    if (filter === 'active') return j.status === 'queued' || j.status === 'running' || j.status === 'paused';
    if (filter === 'failed') return j.status === 'failed' || j.status === 'cancelled';
    return true;
  });

  return (
    <div className="container">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 16, marginBottom: 24 }}>
        <div>
          <h1 style={{ margin: 0 }}>Video learning library</h1>
          <p style={{ margin: '4px 0 0', color: 'var(--rs-ink-soft)' }}>
            All persisted generation jobs and completed educational videos.
          </p>
        </div>
        <Link to="/" className="btn btn-primary">+ New video</Link>
      </div>

      <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap', marginBottom: 24 }}>
        <div style={{ position: 'relative', flex: '1 1 280px' }}>
          <Search size={16} style={{ position: 'absolute', left: 14, top: '50%', transform: 'translateY(-50%)', color: 'var(--rs-ink-soft)' }} />
          <input
            aria-label="Search videos"
            className="input"
            style={{ paddingLeft: 40 }}
            placeholder="Search by repository or title…"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <div className="tabs" style={{ borderBottom: 'none', paddingBottom: 0, marginBottom: 0 }}>
          {(['all', 'completed', 'active', 'failed'] as const).map((f) => (
            <button key={f} type="button" className={`tab ${filter === f ? 'active' : ''}`} onClick={() => setFilter(f)}>
              {f[0].toUpperCase() + f.slice(1)}
            </button>
          ))}
        </div>
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      {filtered.length === 0 ? (
        <div className="card-soft" style={{ color: 'var(--rs-ink-soft)' }}>
          No matching jobs found.
        </div>
      ) : (
        <div className="grid-cards">
          {filtered.map((j) => {
            const isDone = j.status === 'completed' || j.status === 'completed_with_warnings';
            const target = isDone && j.has_video ? `/videos/${j.job_id}` : `/jobs/${j.job_id}`;
            return (
              <Link key={j.job_id} to={target} className="card" style={{ color: 'inherit', textDecoration: 'none', padding: 16 }}>
                <div className="thumb-wrap">
                  {j.has_thumbnail ? (
                    <img src={api.thumbnailUrl(j.job_id)} alt={`${j.owner}/${j.repo} preview`} />
                  ) : (
                    <div style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center', color: 'var(--rs-ink-soft)' }}>
                      <Play size={28} />
                    </div>
                  )}
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginBottom: 6 }}>
                  <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                    <span className="badge badge-teal mono">{j.owner}/{j.repo}</span>
                    <span className="badge">{j.video_type === 'component_deep_dive' ? `Deep dive${j.component_name ? `: ${j.component_name}` : ''}` : 'Overview'}</span>
                  </div>
                  <span className={`badge ${j.status === 'completed' ? 'badge-success' : j.status === 'failed' ? 'badge-danger' : 'badge-amber'}`}>
                    {j.status === 'completed_with_warnings' ? (
                      <><AlertTriangle size={12} /> warnings</>
                    ) : (
                      j.status
                    )}
                  </span>
                </div>
                <h3 style={{ margin: '6px 0', fontSize: '1.06rem' }}>{j.title || `${j.owner}/${j.repo} Overview`}</h3>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '0.82rem', color: 'var(--rs-ink-soft)' }}>
                  <span>{formatDate(j.created_at)} · <span className="mono">{(j.commit_sha || '').slice(0, 8)}</span></span>
                  <span>{j.video_duration_seconds ? formatDuration(j.video_duration_seconds) : '—'}</span>
                </div>
              </Link>
            );
          })}
        </div>
      )}
    </div>
  );
}
