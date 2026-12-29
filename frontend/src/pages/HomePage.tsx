import { useEffect, useState, FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ArrowRight, Film, Loader2, Play, Settings2, AlertTriangle } from 'lucide-react';
import { api, VideoJobSummary } from '../api/client';
import { validateGitHubRepoUrl, formatDuration, formatDate } from '../utils/validation';
import { StickmanBadge } from '../components/StickmanBadge';

const VOICES = [
  { id: 'en-AU-WilliamMultilingualNeural', label: 'William (AU — default)' },
  { id: 'en-US-ChristopherNeural', label: 'Christopher (US)' },
  { id: 'en-US-GuyNeural', label: 'Guy (US)' },
  { id: 'en-US-EricNeural', label: 'Eric (US)' },
  { id: 'en-IN-PrabhatNeural', label: 'Prabhat (IN)' },
];

export function HomePage() {
  const navigate = useNavigate();
  const [repoUrl, setRepoUrl] = useState('');
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [characterStyle, setCharacterStyle] = useState<'stickman' | 'detailed_mascot'>('stickman');
  const [voice, setVoice] = useState(VOICES[0].id);
  const [strictQuality, setStrictQuality] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [jobs, setJobs] = useState<VideoJobSummary[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);

  useEffect(() => {
    api.listJobs()
      .then(setJobs)
      .catch((err) => setLoadError(err instanceof Error ? err.message : 'Unable to reach backend API.'));
  }, []);

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (submitting) return;
    setError(null);
    const check = validateGitHubRepoUrl(repoUrl);
    if (!check.valid || !check.normalized) {
      setError(check.error || 'Invalid GitHub repository URL.');
      return;
    }
    setSubmitting(true);
    try {
      const created = await api.createJob({
        repository_url: check.normalized,
        video_type: 'overview',
        character_style: characterStyle,
        voice,
        strict_quality: strictQuality,
      });
      navigate(`/jobs/${created.job_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start generation job.');
      setSubmitting(false);
    }
  }

  const completed = jobs.filter((j) => j.status === 'completed' || j.status === 'completed_with_warnings');
  const active = jobs.filter((j) => j.status === 'queued' || j.status === 'running' || j.status === 'paused');

  return (
    <div className="container">
      <section className="card" style={{ marginBottom: 32, padding: '36px 32px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14, marginBottom: 12 }}>
          <StickmanBadge size={48} />
          <div>
            <span className="badge badge-teal">Evidence-Grounded Repository Explainers</span>
          </div>
        </div>
        <h1 style={{ fontSize: '2.2rem', lineHeight: 1.15, margin: '8px 0 12px' }}>
          Turn any public GitHub repository into a narrated educational video.
        </h1>
        <p style={{ color: 'var(--rs-ink-soft)', maxWidth: 680, margin: '0 0 24px', fontSize: '1.05rem' }}>
          RepoSketch analyzes source code at a pinned commit, maps architecture, synthesizes narration with word-level
          captions, and renders a 1080p animated walkthrough with our procedural stickman teacher.
        </p>

        <form onSubmit={onSubmit}>
          <label htmlFor="repo-url-input" style={{ display: 'block', fontWeight: 700, marginBottom: 8 }}>
            Public GitHub repository URL
          </label>
          <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
            <input
              id="repo-url-input"
              className="input mono"
              style={{ flex: '1 1 360px' }}
              type="url"
              placeholder="https://github.com/pallets/flask"
              value={repoUrl}
              onChange={(e) => setRepoUrl(e.target.value)}
              disabled={submitting}
              required
            />
            <button type="submit" className="btn btn-primary" disabled={submitting}>
              {submitting ? <Loader2 size={18} className="spinner" /> : <Film size={18} />}
              {submitting ? 'Starting…' : 'Generate overview video'}
            </button>
          </div>

          {error && (
            <div role="alert" className="alert alert-error">
              {error}
            </div>
          )}

          <div style={{ marginTop: 14 }}>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setShowAdvanced((v) => !v)}
              aria-expanded={showAdvanced}
            >
              <Settings2 size={15} />
              {showAdvanced ? 'Hide advanced settings' : 'Advanced settings'}
            </button>
          </div>

          {showAdvanced && (
            <div
              className="card-soft"
              style={{ marginTop: 14, display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 16 }}
            >
              <div>
                <label htmlFor="char-style" style={{ display: 'block', fontWeight: 700, marginBottom: 6 }}>
                  Character style
                </label>
                <select
                  id="char-style"
                  className="select"
                  value={characterStyle}
                  onChange={(e) => setCharacterStyle(e.target.value as 'stickman' | 'detailed_mascot')}
                >
                  <option value="stickman">Procedural stickman (default)</option>
                  <option value="detailed_mascot">Detailed mascot</option>
                </select>
              </div>
              <div>
                <label htmlFor="voice-select" style={{ display: 'block', fontWeight: 700, marginBottom: 6 }}>
                  Narration voice
                </label>
                <select id="voice-select" className="select" value={voice} onChange={(e) => setVoice(e.target.value)}>
                  {VOICES.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.label}
                    </option>
                  ))}
                </select>
              </div>
              <div style={{ display: 'flex', alignItems: 'flex-end' }}>
                <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontWeight: 600, cursor: 'pointer' }}>
                  <input
                    type="checkbox"
                    checked={strictQuality}
                    onChange={(e) => setStrictQuality(e.target.checked)}
                  />
                  Strict educational quality gate
                </label>
              </div>
            </div>
          )}
        </form>
      </section>

      {loadError && <div className="alert alert-error">Backend error: {loadError}</div>}

      {active.length > 0 && (
        <section style={{ marginBottom: 32 }}>
          <h2 style={{ marginBottom: 14 }}>Active &amp; interrupted jobs</h2>
          <div className="grid-cards">
            {active.map((j) => (
              <Link key={j.job_id} to={`/jobs/${j.job_id}`} className="card-soft" style={{ color: 'inherit', textDecoration: 'none' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
                  <strong className="mono">{j.owner}/{j.repo}</strong>
                  <span className="badge badge-amber">{j.status}</span>
                </div>
                <div style={{ fontSize: '0.88rem', color: 'var(--rs-ink-soft)' }}>
                  Stage: {j.current_stage || 'queued'}
                </div>
              </Link>
            ))}
          </div>
        </section>
      )}

      <section>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 }}>
          <h2 style={{ margin: 0 }}>Recent videos</h2>
          <Link to="/library" style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontWeight: 700 }}>
            View full library <ArrowRight size={16} />
          </Link>
        </div>

        {completed.length === 0 ? (
          <div className="card-soft" style={{ color: 'var(--rs-ink-soft)' }}>
            No completed videos yet. Paste a public GitHub repository URL above to generate your first video.
          </div>
        ) : (
          <div className="grid-cards">
            {completed.slice(0, 6).map((j) => (
              <Link key={j.job_id} to={`/videos/${j.job_id}`} className="card" style={{ color: 'inherit', textDecoration: 'none', padding: 16 }}>
                <div className="thumb-wrap">
                  {j.has_thumbnail ? (
                    <img src={api.thumbnailUrl(j.job_id)} alt={`${j.owner}/${j.repo} preview`} />
                  ) : (
                    <div style={{ height: '100%', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                      <Play size={32} color="var(--rs-teal)" />
                    </div>
                  )}
                </div>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, marginBottom: 4 }}>
                  <span className="badge badge-teal mono">{j.owner}/{j.repo}</span>
                  <span style={{ fontSize: '0.82rem', fontWeight: 700, color: 'var(--rs-ink-soft)' }}>
                    {formatDuration(j.video_duration_seconds)}
                  </span>
                </div>
                <h3 style={{ margin: '6px 0', fontSize: '1.08rem' }}>{j.title || `${j.owner}/${j.repo} Overview`}</h3>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', fontSize: '0.82rem', color: 'var(--rs-ink-soft)' }}>
                  <span>{formatDate(j.created_at)} · <span className="mono">{(j.commit_sha || '').slice(0, 8)}</span></span>
                  {j.status === 'completed_with_warnings' && (
                    <span className="badge badge-amber"><AlertTriangle size={12} /> Warnings</span>
                  )}
                </div>
              </Link>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
