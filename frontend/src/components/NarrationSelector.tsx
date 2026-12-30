import { useEffect, useState } from 'react';
import { api, NarrationLanguage, NarrationOptions } from '../api/client';

interface Props {
  language: NarrationLanguage;
  voice: string;
  onChange: (language: NarrationLanguage, voice: string) => void;
  disabled?: boolean;
}

export function NarrationSelector({ language, voice, onChange, disabled = false }: Props) {
  const [options, setOptions] = useState<NarrationOptions | null>(null);
  const [error, setError] = useState('');
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    let active = true;
    api.narrationOptions()
      .then(value => { if (active) setOptions(value); })
      .catch(err => { if (active) setError(err instanceof Error ? err.message : 'Could not load narration options.'); });
    return () => { active = false; };
  }, [retry]);

  useEffect(() => {
    const selected = options?.languages.find(option => option.id === language);
    if (selected && !selected.voices.some(option => option.id === voice)) {
      onChange(language, selected.default_voice);
    }
  }, [options, language, voice, onChange]);

  if (!options) {
    return error ? (
      <div role="alert" className="alert alert-warn">
        {error} <button type="button" className="btn" onClick={() => {
          setError('');
          setRetry(value => value + 1);
        }}>Retry voices</button>
      </div>
    ) : <p role="status">Loading narration voices...</p>;
  }

  const selected = options.languages.find(option => option.id === language);
  return (
    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit,minmax(190px,1fr))', gap: 12 }}>
      <div>
        <label htmlFor="narration-language" className="field-label">Audio language (English visuals)</label>
        <select id="narration-language" className="select" value={language} disabled={disabled}
          onChange={event => {
            const option = options.languages.find(item => item.id === event.target.value);
            if (option) onChange(option.id, option.default_voice);
          }}>
          {options.languages.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
        </select>
      </div>
      <div>
        <label htmlFor="narration-voice" className="field-label">Narration voice</label>
        <select id="narration-voice" className="select" value={voice} disabled={disabled}
          onChange={event => onChange(language, event.target.value)}>
          {selected?.voices.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}
        </select>
        {voice === 'gemini-Achird' && <small>Uses Gemini's configured free speech quota. Resume later if quota is exhausted.</small>}
      </div>
    </div>
  );
}
