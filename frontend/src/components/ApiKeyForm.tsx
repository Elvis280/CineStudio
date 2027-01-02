import { FormEvent, useEffect, useState } from 'react';
import { CheckCircle2, ExternalLink, KeyRound, LockKeyhole } from 'lucide-react';
import { api, CredentialStatus } from '../api/client';

interface Props {
  onSaved?: (status: CredentialStatus) => void;
  onContinue?: () => void;
  onBusyChange?: (busy: boolean) => void;
}

export function ApiKeyForm({ onSaved, onContinue, onBusyChange }: Props) {
  const [status, setStatus] = useState<CredentialStatus | null>(null);
  const [groq, setGroq] = useState('');
  const [gemini, setGemini] = useState('');
  const [github, setGithub] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    api.credentialStatus()
      .then(value => { if (active) setStatus(value); })
      .catch(err => { if (active) setError(err instanceof Error ? err.message : 'Could not load API settings.'); });
    return () => { active = false; };
  }, [retry]);

  function updateBusy(value: boolean) {
    setBusy(value);
    onBusyChange?.(value);
  }

  function resetInputs() {
    setGroq('');
    setGemini('');
    setGithub('');
    setConfirmed(false);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    const hasLlm = Boolean(groq.trim() || gemini.trim());
    const hasGithub = Boolean(github.trim());
    if (busy || (!hasLlm && !hasGithub) || (hasLlm && !confirmed)) return;
    updateBusy(true);
    setError('');
    setMessage('');
    try {
      const next = await api.configureCredentials({
        groq_api_key: groq.trim(),
        gemini_api_key: gemini.trim(),
        github_token: github.trim(),
        free_tier_confirmed: confirmed,
      });
      setStatus(next);
      resetInputs();
      setMessage(hasLlm ? 'Your API keys are active for new jobs.' : 'Your GitHub token is active for repository ingestion.');
      onSaved?.(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save credentials.');
    } finally {
      updateBusy(false);
    }
  }

  async function clear() {
    updateBusy(true);
    setError('');
    setMessage('');
    try {
      setStatus(await api.clearCredentials());
      resetInputs();
      setMessage('Runtime keys cleared. Existing server configuration restored.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not clear credentials.');
    } finally {
      updateBusy(false);
    }
  }

  const configured = status && (status.groq_configured || status.gemini_configured);
  const hasLlmInput = Boolean(groq.trim() || gemini.trim());
  const hasAnyInput = hasLlmInput || Boolean(github.trim());
  return (
    <div className="credential-form">
      {error && <div role="alert" className="alert alert-error">
        {error} {!status && <button className="btn btn-sm" onClick={() => { setError(''); setRetry(value => value + 1); }}>Retry connection</button>}
      </div>}
      {message && <p className="credential-success" role="status"><CheckCircle2 size={17}/>{message}</p>}
      {status && <div className="credential-status">
        <span>Current mode: <strong>{status.mode === 'byok' ? 'Your keys' : 'Server configuration'}</strong></span>
        <span>Groq: <strong>{status.groq_configured ? 'Configured' : 'Not configured'}</strong></span>
        <span>Gemini: <strong>{status.gemini_configured ? 'Configured' : 'Not configured'}</strong></span>
        <span>GitHub: <strong>{status.github_configured ? 'Configured (5,000 req/hr)' : 'Not configured (60 req/hr)'}</strong></span>
      </div>}
      <form onSubmit={save} autoComplete="off">
        <div className="credential-provider">
          <div className="credential-provider-header">
            <div><label htmlFor="groq-key">Groq API key</label><small>Planning &amp; visual direction</small></div>
            <a className="btn btn-sm credential-key-link" href="https://console.groq.com/keys" target="_blank" rel="noopener noreferrer">
              Generate key <ExternalLink size={14}/>
            </a>
          </div>
          <input id="groq-key" name="groq-key" type="password" autoComplete="new-password" spellCheck={false}
            className="input mono" placeholder="Paste your Groq key" value={groq} disabled={busy} onChange={event => setGroq(event.target.value)}/>
        </div>
        <div className="credential-provider">
          <div className="credential-provider-header">
            <div><label htmlFor="gemini-key">Google Gemini API key</label><small>Scriptwriting, translation &amp; Hinglish voice</small></div>
            <a className="btn btn-sm credential-key-link" href="https://aistudio.google.com/apikey" target="_blank" rel="noopener noreferrer">
              Generate key <ExternalLink size={14}/>
            </a>
          </div>
          <input id="gemini-key" name="gemini-key" type="password" autoComplete="new-password" spellCheck={false}
            className="input mono" placeholder="Paste your Gemini key" value={gemini} disabled={busy} onChange={event => setGemini(event.target.value)}/>
        </div>
        <div className="credential-provider">
          <div className="credential-provider-header">
            <div><label htmlFor="github-token">GitHub Personal Access Token</label><small>Optional · raises GitHub limit from 60 to 5,000 req/hr (public read-only)</small></div>
            <a className="btn btn-sm credential-key-link" href="https://github.com/settings/tokens" target="_blank" rel="noopener noreferrer">
              Generate token <ExternalLink size={14}/>
            </a>
          </div>
          <input id="github-token" name="github-token" type="password" autoComplete="new-password" spellCheck={false}
            className="input mono" placeholder="Paste your GitHub token (optional)" value={github} disabled={busy} onChange={event => setGithub(event.target.value)}/>
        </div>
        <p className="credential-hint">Enter at least one LLM key (or just a GitHub token). Blank LLM providers are disabled when saving your own keys; an existing GitHub token is preserved if left blank.</p>
        <label className="credential-confirm">
          <input type="checkbox" checked={confirmed} disabled={busy} onChange={event => setConfirmed(event.target.checked)}/>
          <span>I confirm my supplied LLM accounts use unbilled free tiers. RepoSketch cannot verify provider billing settings.</span>
        </label>
        <div className="credential-actions">
          <button className="btn btn-primary" type="submit" disabled={busy || !status || !hasAnyInput || (hasLlmInput && !confirmed)}>
            <KeyRound size={16}/> {busy ? 'Saving…' : onContinue ? 'Save keys & continue' : configured ? 'Update API key' : 'Use my keys'}
          </button>
          {onContinue && configured && <button className="btn" type="button" disabled={busy} onClick={onContinue}>Continue with configured keys</button>}
          {!onContinue && status?.mode === 'byok' && <button className="btn" type="button" disabled={busy} onClick={clear}>Clear keys</button>}
        </div>
      </form>
      <p className="credential-privacy"><LockKeyhole size={15}/> Runtime keys stay in server memory until cleared or restarted. To keep keys across Docker restarts, add <code>GROQ_API_KEY</code>, <code>GEMINI_API_KEY</code>, and <code>GITHUB_TOKEN</code> to your local <code>.env</code> file — you can still override them here anytime.</p>
    </div>
  );
}
