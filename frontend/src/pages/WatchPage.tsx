import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { AlertTriangle, Copy, Download, ExternalLink, Search, Check, Film, Play } from 'lucide-react';
import { api, ArchitectureComponent, JobDetails, VideoJobSummary } from '../api/client';
import { formatDuration } from '../utils/validation';

export function WatchPage() {
  const { jobId = '' } = useParams();
  const navigate = useNavigate();
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const [details, setDetails] = useState<JobDetails | null>(null);
  const [relatedJobs, setRelatedJobs] = useState<VideoJobSummary[]>([]);
  const [startingDive, setStartingDive] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [playbackRate, setPlaybackRate] = useState(1);
  const [tab, setTab] = useState<'transcript' | 'architecture' | 'evidence'>('transcript');
  const [selectedComp, setSelectedComp] = useState<ArchitectureComponent | null>(null);
  const [transcriptQuery, setTranscriptQuery] = useState('');
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    api.getDetails(jobId)
      .then((d) => {
        setDetails(d);
        if (d.architecture?.components?.length) {
          setSelectedComp(d.architecture.components[0]);
        }
        api.listRepoVideos(d.job.owner, d.job.repo)
          .then((rv) => setRelatedJobs([...rv.overviews, ...rv.deep_dives]))
          .catch(() => {});
      })
      .catch((err) => setError(err instanceof Error ? err.message : 'Unable to load video details.'));
  }, [jobId]);

  async function startComponentDeepDive(comp: ArchitectureComponent) {
    if (!details || startingDive) return;
    setStartingDive(true);
    try {
      const created = await api.createJob({
        repository_url: details.job.repository_url,
        video_type: 'component_deep_dive',
        commit_sha: details.job.commit_sha || undefined,
        component_id: comp.id,
        parent_job_id: details.job.job_id,
        character_style: details.job.character_style,
        voice: details.job.voice,
      });
      if (created.status === 'completed' || created.status === 'completed_with_warnings') {
        navigate(`/videos/${created.job_id}`);
      } else {
        navigate(`/jobs/${created.job_id}`);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to start component deep dive.');
      setStartingDive(false);
    }
  }

  function seekTo(sec: number) {
    const el = videoRef.current;
    if (!el) return;
    el.currentTime = Math.max(0, sec);
    el.play().catch(() => {
      // autoplay might be paused by user preference
    });
  }

  function changeSpeed(rate: number) {
    setPlaybackRate(rate);
    if (videoRef.current) videoRef.current.playbackRate = rate;
  }

  async function copyTranscript() {
    if (!details) return;
    const text = details.chapters
      .map((c) => `## ${c.title}\n${c.narration.join('\n\n')}`)
      .join('\n\n');
    await navigator.clipboard.writeText(text);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  }

  if (error) {
    return (
      <div className="container">
        <div className="alert alert-error">{error}</div>
        <Link to="/library" className="btn">Back to library</Link>
      </div>
    );
  }
  if (!details) {
    return <div className="container"><div className="card-soft">Loading video…</div></div>;
  }

  const { job, chapters, architecture, evidence, quality } = details;
  const activeChapter = [...chapters].reverse().find((c) => currentTime >= c.start_seconds) || chapters[0];
  const ghRepoUrl = `https://github.com/${job.owner}/${job.repo}`;
  const commitSha = job.commit_sha || evidence.commit_sha || '';
  const issues = quality.after_revision?.issues || [];
  const qLower = transcriptQuery.trim().toLowerCase();

  return (
    <div className="container">
      <div style={{ marginBottom: 18, display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12 }}>
        <div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
            <a href={ghRepoUrl} target="_blank" rel="noreferrer" className="badge badge-teal mono">
              {job.owner}/{job.repo} <ExternalLink size={12} />
            </a>
            {commitSha && (
              <a href={`${ghRepoUrl}/tree/${commitSha}`} target="_blank" rel="noreferrer" className="badge mono">
                commit {commitSha.slice(0, 10)}
              </a>
            )}
          </div>
          <h1 style={{ margin: 0 }}>{details.title}</h1>
        </div>
        <div style={{ display: 'flex', gap: 10, alignItems: 'center' }}>
          <label htmlFor="speed-select" style={{ fontSize: '0.85rem', fontWeight: 700, color: 'var(--rs-ink-soft)' }}>
            Speed
          </label>
          <select
            id="speed-select"
            className="select"
            style={{ width: 'auto', padding: '6px 10px' }}
            value={playbackRate}
            onChange={(e) => changeSpeed(Number(e.target.value))}
          >
            {[0.75, 1, 1.25, 1.5, 2].map((r) => (
              <option key={r} value={r}>{r}x</option>
            ))}
          </select>
          {details.has_video && (
            <a className="btn btn-sm" href={api.videoUrl(job.job_id)} download={`${job.repo}_overview.mp4`}>
              <Download size={15} /> MP4
            </a>
          )}
        </div>
      </div>

      <div className="watch-layout">
        <div>
          <div className="video-shell">
            {details.has_video ? (
              <video
                ref={videoRef}
                controls
                preload="metadata"
                src={api.videoUrl(job.job_id)}
                onTimeUpdate={(e) => setCurrentTime(e.currentTarget.currentTime)}
              >
                {details.has_captions && (
                  <track kind="captions" label="English" srcLang="en" src={api.captionsUrl(job.job_id)} default />
                )}
              </video>
            ) : (
              <div style={{ padding: 64, textAlign: 'center', color: '#fff' }}>Video file not available yet.</div>
            )}
          </div>

          {issues.length > 0 && (
            <div className="alert alert-warn" style={{ marginTop: 16 }}>
              <strong><AlertTriangle size={14} style={{ verticalAlign: 'middle' }} /> Automated quality notes</strong> (not independent expert review):
              <ul style={{ margin: '6px 0 0', paddingLeft: 20 }}>
                {issues.map((it, idx) => (
                  <li key={idx}><strong>{it.category}:</strong> {it.message}</li>
                ))}
              </ul>
            </div>
          )}

          <div className="card" style={{ marginTop: 20 }}>
            <div className="tabs" role="tablist">
              <button type="button" role="tab" aria-selected={tab === 'transcript'} className={`tab ${tab === 'transcript' ? 'active' : ''}`} onClick={() => setTab('transcript')}>
                Transcript
              </button>
              <button type="button" role="tab" aria-selected={tab === 'architecture'} className={`tab ${tab === 'architecture' ? 'active' : ''}`} onClick={() => setTab('architecture')}>
                Architecture
              </button>
              <button type="button" role="tab" aria-selected={tab === 'evidence'} className={`tab ${tab === 'evidence' ? 'active' : ''}`} onClick={() => setTab('evidence')}>
                Source &amp; evidence ({evidence.excerpts?.length || 0})
              </button>
            </div>

            {tab === 'transcript' && (
              <div>
                <div style={{ display: 'flex', gap: 10, marginBottom: 14 }}>
                  <div style={{ position: 'relative', flex: 1 }}>
                    <Search size={15} style={{ position: 'absolute', left: 12, top: '50%', transform: 'translateY(-50%)', color: 'var(--rs-ink-soft)' }} />
                    <input
                      className="input"
                      style={{ paddingLeft: 36, paddingTop: 8, paddingBottom: 8 }}
                      placeholder="Search transcript…"
                      value={transcriptQuery}
                      onChange={(e) => setTranscriptQuery(e.target.value)}
                    />
                  </div>
                  <button type="button" className="btn btn-sm" onClick={copyTranscript}>
                    {copied ? <Check size={15} /> : <Copy size={15} />}
                    {copied ? 'Copied' : 'Copy all'}
                  </button>
                </div>
                {chapters.map((ch) => {
                  const paras = ch.narration.filter((p) => !qLower || p.toLowerCase().includes(qLower) || ch.title.toLowerCase().includes(qLower));
                  if (paras.length === 0) return null;
                  return (
                    <div key={ch.chapter_id} style={{ marginBottom: 18 }}>
                      <button
                        type="button"
                        onClick={() => seekTo(ch.start_seconds)}
                        style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer', fontWeight: 800, color: 'var(--rs-teal)', fontSize: '1rem', marginBottom: 6 }}
                      >
                        <span className="mono">[{formatDuration(ch.start_seconds)}]</span> {ch.title}
                      </button>
                      {paras.map((p, idx) => (
                        <p key={idx} style={{ margin: '0 0 8px', color: 'var(--rs-ink)' }}>{p}</p>
                      ))}
                    </div>
                  );
                })}
              </div>
            )}

            {tab === 'architecture' && (
              <div>
                {!architecture ? (
                  <p style={{ color: 'var(--rs-ink-soft)' }}>No architecture artifact persisted for this job.</p>
                ) : (
                  <div>
                    <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 12 }}>
                      <span className="badge badge-teal">Provider: {architecture.provider_name || 'gitdiagram'}</span>
                      <span className="badge badge-amber">Commit version status: {architecture.version_status || 'unknown'}</span>
                      <span className="badge badge-success">On-demand deep dives enabled</span>
                    </div>
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(220px, 1fr))', gap: 10, marginBottom: 14 }}>
                      {(architecture.components || []).map((c) => (
                        <button
                          key={c.id}
                          type="button"
                          onClick={() => setSelectedComp(c)}
                          className={`chapter-btn ${selectedComp?.id === c.id ? 'active' : ''}`}
                          style={{ marginBottom: 0, flexDirection: 'column', gap: 2 }}
                        >
                          <strong style={{ fontSize: '0.9rem' }}>{c.name}</strong>
                          <span style={{ fontSize: '0.76rem', color: 'var(--rs-ink-soft)' }}>{c.group || 'Component'}</span>
                        </button>
                      ))}
                    </div>
                    {selectedComp && (() => {
                      const existing = relatedJobs.find(
                        (rj) => rj.video_type === 'component_deep_dive' && rj.component_id === selectedComp.id
                      );
                      const isExistingDone = existing && (existing.status === 'completed' || existing.status === 'completed_with_warnings');
                      return (
                        <div className="card-soft">
                          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', flexWrap: 'wrap', gap: 12, marginBottom: 8 }}>
                            <div>
                              <h3 style={{ margin: '0 0 4px' }}>{selectedComp.name}</h3>
                              <p style={{ margin: 0, fontSize: '0.88rem', color: 'var(--rs-ink-soft)' }}>
                                ID: <span className="mono">{selectedComp.id}</span> · Group: {selectedComp.group || '—'}
                              </p>
                            </div>
                            <div style={{ display: 'flex', gap: 8 }}>
                              {isExistingDone && existing && (
                                <Link to={`/videos/${existing.job_id}`} className="btn btn-sm btn-primary">
                                  <Play size={14} /> Open deep dive
                                </Link>
                              )}
                              {!isExistingDone && existing && (
                                <Link to={`/jobs/${existing.job_id}`} className="btn btn-sm">
                                  Status: {existing.status}
                                </Link>
                              )}
                              {!existing && (
                                <button
                                  type="button"
                                  className="btn btn-sm btn-primary"
                                  disabled={startingDive}
                                  onClick={() => startComponentDeepDive(selectedComp)}
                                >
                                  <Film size={14} /> {startingDive ? 'Starting…' : 'Generate deep dive'}
                                </button>
                              )}
                            </div>
                          </div>
                          {selectedComp.source_references?.length ? (
                            <ul style={{ margin: 0, paddingLeft: 18 }}>
                              {selectedComp.source_references.map((sr, i) => (
                                <li key={i} className="mono" style={{ fontSize: '0.84rem' }}>
                                  {commitSha ? (
                                    <a href={`${ghRepoUrl}/blob/${commitSha}/${sr.path}`} target="_blank" rel="noreferrer">
                                      {sr.path}
                                    </a>
                                  ) : sr.path}{' '}
                                  ({sr.validated ? 'validated' : 'unverified'})
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <span style={{ fontSize: '0.85rem', color: 'var(--rs-ink-soft)' }}>No source references attached.</span>
                          )}
                        </div>
                      );
                    })()}
                  </div>
                )}
              </div>
            )}

            {tab === 'evidence' && (
              <div>
                {(evidence.excerpts || []).length === 0 ? (
                  <p style={{ color: 'var(--rs-ink-soft)' }}>No pinned source excerpts stored for this job.</p>
                ) : (
                  (evidence.excerpts || []).map((ex) => (
                    <div key={ex.evidence_id} className="card-soft" style={{ marginBottom: 14 }}>
                      <div style={{ display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8 }}>
                        <a
                          href={`${ghRepoUrl}/blob/${ex.commit_sha}/${ex.file_path}#L${ex.start_line}-L${ex.end_line}`}
                          target="_blank"
                          rel="noreferrer"
                          className="mono"
                          style={{ fontWeight: 700, fontSize: '0.88rem' }}
                        >
                          {ex.file_path}:{ex.start_line}-{ex.end_line} <ExternalLink size={12} />
                        </a>
                        <span className="badge badge-success">{ex.symbol || 'source'} · pinned</span>
                      </div>
                      <pre className="code-box">{ex.content}</pre>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        </div>

        <aside className="card" style={{ position: 'sticky', top: 76 }}>
          <h2 style={{ margin: '0 0 4px', fontSize: '1.15rem' }}>Chapters</h2>
          <p style={{ margin: '0 0 14px', fontSize: '0.84rem', color: 'var(--rs-ink-soft)' }}>
            Real compiled timestamps — click to seek.
          </p>
          {chapters.map((ch) => {
            const isActive = activeChapter?.chapter_id === ch.chapter_id;
            return (
              <button
                key={ch.chapter_id}
                type="button"
                className={`chapter-btn ${isActive ? 'active' : ''}`}
                onClick={() => seekTo(ch.start_seconds)}
              >
                <span className="mono" style={{ fontWeight: 800, color: 'var(--rs-teal)', fontSize: '0.85rem', paddingTop: 2 }}>
                  {formatDuration(ch.start_seconds)}
                </span>
                <div>
                  <div style={{ fontWeight: 700, fontSize: '0.94rem' }}>{ch.title}</div>
                  <div style={{ fontSize: '0.78rem', color: 'var(--rs-ink-soft)', marginTop: 2 }}>
                    {ch.template.replace(/_/g, ' ')} · {formatDuration(ch.duration_seconds)}
                  </div>
                </div>
              </button>
            );
          })}
        </aside>
      </div>
    </div>
  );
}
