import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Search, Trash2 } from 'lucide-react';
import { api } from '../api/client';
import { useJobs } from '../hooks/useJobs';
import { JobCard, isCompleted } from '../components/JobCard';

export function LibraryPage() {
  const { jobs, error, loading, reload } = useJobs();
  const [query, setQuery] = useState('');
  const [deleting, setDeleting] = useState<string | null>(null);
  const [deleteError, setDeleteError] = useState('');
  async function remove(jobId: string) {
    if (!window.confirm('Delete this job and its generated files? This cannot be undone.')) return;
    setDeleting(jobId); setDeleteError('');
    try { await api.deleteJob(jobId); await reload(); }
    catch (err) { setDeleteError(err instanceof Error ? err.message : 'Could not delete job.'); }
    finally { setDeleting(null); }
  }
  const [filter, setFilter] = useState<'all' | 'completed' | 'active' | 'failed'>('all');
  const filtered = jobs.filter((j) => {
    const q = query.trim().toLowerCase();
    const matchesQuery =
      !q || `${j.owner}/${j.repo}`.toLowerCase().includes(q) || (j.title || '').toLowerCase().includes(q);
    if (!matchesQuery) return false;
    if (filter === 'completed') return isCompleted(j);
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
            Your completed videos and recoverable generation jobs.
          </p>
        </div>
        <Link to="/generate" className="btn btn-primary">+ New video</Link>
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

      {deleteError && <div role="alert" className="alert alert-error">{deleteError}</div>}
      {error && <div role="alert" className="alert alert-error">{error} <button className="btn" onClick={reload}>Retry</button></div>}

      {loading && jobs.length === 0 ? <p role="status">Loading library...</p> : error && jobs.length === 0 ? null : filtered.length === 0 ? (
        <div className="card-soft" style={{ color: 'var(--rs-ink-soft)' }}>
          No matching jobs found.
        </div>
      ) : (
        <div className="grid-cards">
          {filtered.map(job => (
            <div key={job.job_id} style={{position: "relative"}}>
              <JobCard job={job} />
              {!['queued', 'running'].includes(job.status) && (
                <button type="button" className="btn btn-sm" style={{marginTop: 8}}
                  disabled={deleting !== null} onClick={() => void remove(job.job_id)}
                  aria-label={`Delete ${job.title || job.repo}`}>
                  <Trash2 size={14} /> {deleting === job.job_id ? 'Deleting...' : 'Delete'}
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
