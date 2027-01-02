import { useState, useEffect, FormEvent } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowRight, FileImage, KeyRound, Loader2 } from 'lucide-react';
import { api, CredentialStatus, NarrationLanguage } from '../api/client';
import { validateGitHubRepoUrl } from '../utils/validation';
import { StickmanBadge } from '../components/StickmanBadge';
import { useJobs } from '../hooks/useJobs';
import { JobCard, isCompleted } from '../components/JobCard';
import { ApiKeyDialog } from '../components/ApiKeyDialog';
import { NarrationSelector } from '../components/NarrationSelector';

export function HomePage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [voiceRevision, setVoiceRevision] = useState(0);
  const showKeyDialog = searchParams.get('setup') === 'keys';

  function closeKeyDialog() {
    setSearchParams({}, { replace: true });
  }

  function keysSaved() {
    setVoiceRevision(value => value + 1);
    closeKeyDialog();
  }

  const [repoUrl, setRepoUrl] = useState('');
  const [language,setLanguage]=useState<NarrationLanguage>('english');
  const [voice, setVoice] = useState('en-AU-WilliamMultilingualNeural');
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [credStatus, setCredStatus] = useState<CredentialStatus | null>(null);
  const [credLoaded, setCredLoaded] = useState(false);
  const { jobs, error: loadError, loading, reload } = useJobs();

  useEffect(() => {
    let active = true;
    api.credentialStatus()
      .then((s) => { if (active) { setCredStatus(s); setCredLoaded(true); } })
      .catch(() => { if (active) { setCredStatus(null); setCredLoaded(true); } });
    return () => { active = false; };
  }, [voiceRevision]);

  const apiConfigured = Boolean(credStatus && (credStatus.groq_configured || credStatus.gemini_configured));

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (submitting || !apiConfigured) return;
    setError(null);
    const check = validateGitHubRepoUrl(repoUrl);
    if (!check.valid || !check.normalized) {
      setError(check.error || 'Invalid GitHub repository URL.');
      return;
    }
    const gitDiagramUrl = check.normalized.replace(/^https:\/\/github\.com\//i, 'https://gitdiagram.com/');
    window.open(gitDiagramUrl, '_blank', 'noopener,noreferrer');
    setSubmitting(true);
    try {
      const created = await api.createJob({
        repository_url: check.normalized,
        video_type: 'overview',
        voice,
        narration_language:language,
        review_diagram:true,
      });
      navigate(`/jobs/${created.job_id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start generation job.');
      void reload();
    } finally {
      setSubmitting(false);
    }
  }

  const completed = jobs.filter(isCompleted);
  const active = jobs.filter((j) => j.status === 'queued' || j.status === 'running' || j.status === 'paused' || j.status === 'failed');

  return (
    <div className="container">
      {showKeyDialog && <ApiKeyDialog onClose={closeKeyDialog} onSaved={keysSaved}/>}
      <section className="card" style={{ marginBottom: 32, padding: '36px 32px' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 14, marginBottom: 12 }}>
          <StickmanBadge size={48} />
          <div>
            <span className="badge badge-teal">Evidence-Grounded Repository Explainers</span>
          </div>
        </div>
        <h1 style={{ fontSize: '2.2rem', lineHeight: 1.15, margin: '8px 0 12px' }}>
          Turn a GitHub repository into an animated explainer.
        </h1>
        <p style={{ color: 'var(--rs-ink-soft)', maxWidth: 680, margin: '0 0 24px', fontSize: '1.05rem' }}>
          Paste a public repository URL, review its architecture diagram, and generate a narrated 1080p video.
        </p>

        {credLoaded && !apiConfigured ? (
          <div role="alert" className="alert alert-warn" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12, marginBottom: 18 }}>
            <span>Add a free <strong>Groq</strong> or <strong>Gemini</strong> API key before generating a video.</span>
            <button type="button" className="btn btn-primary" onClick={() => setSearchParams({ setup: 'keys' })}>
              <KeyRound size={16} /> Configure API keys
            </button>
          </div>
        ) : (
          <p style={{marginBottom:16,color:'var(--rs-ink-soft)'}}>Using your own Groq or Gemini account? <button type="button" className="text-button" onClick={() => setSearchParams({ setup: 'keys' })}>Configure API keys</button>.</p>
        )}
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
            <button type="submit" className="btn btn-primary" disabled={submitting || !apiConfigured} title={!apiConfigured ? 'Configure a Groq or Gemini API key first' : undefined}>
              {submitting ? <Loader2 size={18} className="spinner" /> : <FileImage size={18} />}
              {submitting ? 'Preparing...' : 'Prepare diagram'}
            </button>
          </div>

          <div style={{marginTop:14}}><NarrationSelector key={voiceRevision} language={language} voice={voice} disabled={submitting} onChange={(l,v)=>{setLanguage(l);setVoice(v)}}/></div>
          {error && (
            <div role="alert" className="alert alert-error">
              {error}
            </div>
          )}

        </form>
      </section>

      {loadError && <div className="alert alert-error">Backend error: {loadError} <button className="btn" onClick={reload}>Retry</button></div>}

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

        {loading && jobs.length === 0 ? <p role="status">Loading recent videos...</p> : loadError && jobs.length === 0 ? null : completed.length === 0 ? (
          <div className="card-soft" style={{ color: 'var(--rs-ink-soft)' }}>
            No completed videos yet. Paste a public GitHub repository URL above to prepare its diagram.
          </div>
        ) : (
          <div className="grid-cards">
            {completed.slice(0, 6).map(job => <JobCard key={job.job_id} job={job} />)}
          </div>
        )}
      </section>
    </div>
  );
}
