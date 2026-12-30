import { useEffect, useRef, useState } from 'react';
import { KeyRound, X } from 'lucide-react';
import { ApiKeyForm } from './ApiKeyForm';

interface Props {
  onClose: () => void;
  onSaved: () => void;
}

export function ApiKeyDialog({ onClose, onSaved }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => { element?.close(); };
  }, []);

  return (
    <dialog ref={dialog} className="credential-dialog" aria-labelledby="key-dialog-title"
      onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}>
      <div className="credential-dialog-heading">
        <span className="credential-dialog-icon"><KeyRound size={23}/></span>
        <button type="button" className="credential-close" aria-label="Close API key setup" disabled={busy} onClick={onClose}><X size={21}/></button>
      </div>
      <h2 id="key-dialog-title">Connect your AI providers</h2>
      <p className="credential-intro">Create free API keys in the official consoles, then paste them here to start generating videos.</p>
      <ApiKeyForm onSaved={onSaved} onContinue={onClose} onBusyChange={setBusy}/>
    </dialog>
  );
}
