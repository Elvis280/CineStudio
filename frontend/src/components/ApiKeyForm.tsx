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
    setConfirmed(false);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    if (busy || !confirmed || (!groq.trim() && !gemini.trim())) return;
    updateBusy(true);
    setError('');
    setMessage('');
    try {
      const next = await api.configureCredentials({
        groq_api_key: groq.trim(), gemini_api_key: gemini.trim(), free_tier_confirmed: confirmed,
      });
      setStatus(next);
      resetInputs();
      setMessage('Your API keys are active for new jobs.');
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
        <p className="credential-hint">At least one key is required. Both are recommended. Blank providers are disabled when you save your own keys.</p>
        <label className="credential-confirm">
          <input type="checkbox" checked={confirmed} disabled={busy} onChange={event => setConfirmed(event.target.checked)}/>
          <span>I confirm my supplied accounts use unbilled free tiers. RepoSketch cannot verify provider billing settings.</span>
        </label>
        <div className="credential-actions">
          <button className="btn btn-primary" type="submit" disabled={busy || !status || !confirmed || (!groq.trim() && !gemini.trim())}>
            <KeyRound size={16}/> {busy ? 'Saving…' : onContinue ? 'Save keys & continue' : 'Use my keys'}
          </button>
          {onContinue && configured && <button className="btn" type="button" disabled={busy} onClick={onContinue}>Continue with configured keys</button>}
          {!onContinue && status?.mode === 'byok' && <button className="btn" type="button" disabled={busy} onClick={clear}>Clear keys</button>}
        </div>
      </form>
      <p className="credential-privacy"><LockKeyhole size={15}/> Keys stay in server memory until cleared or restarted. They aren't saved in videos or browser storage.</p>
    </div>
  );
}
