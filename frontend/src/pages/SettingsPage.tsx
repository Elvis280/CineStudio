import { Link } from 'react-router-dom';
import { ApiKeyForm } from '../components/ApiKeyForm';

export function SettingsPage() {
  return (
    <div className="container">
      <section className="card settings-card">
        <span className="badge badge-teal">Provider settings</span>
        <h1>Bring your own API keys</h1>
        <p>Configure your free Groq and Gemini accounts and optional GitHub token for this private workspace.</p>
        <ApiKeyForm />
        <p className="credential-hint">No fixed per-video request limit. Provider rate limits, tokens and actual account quotas still apply.</p>
        <Link to="/" className="btn">Generate a video</Link>
      </section>
    </div>
  );
}
