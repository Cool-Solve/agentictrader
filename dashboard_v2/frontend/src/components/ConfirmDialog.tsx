import { useState } from 'react';

interface Props {
  open: boolean;
  title: string;
  message: string;
  confirmLabel?: string;
  confirmText?: string; // If set, user must type this exact text to confirm
  danger?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export default function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = 'Confirm',
  confirmText,
  danger = false,
  onConfirm,
  onCancel,
}: Props) {
  const [input, setInput] = useState('');

  if (!open) return null;

  const canConfirm = confirmText ? input === confirmText : true;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60">
      <div className="bg-surface-light border border-border rounded-lg p-6 max-w-md w-full mx-4">
        <h3 className="text-base font-semibold text-white mb-2">{title}</h3>
        <p className="text-sm text-muted mb-4">{message}</p>

        {confirmText && (
          <div className="mb-4">
            <p className="text-xs text-muted mb-1">
              Type <span className="font-mono text-white">{confirmText}</span> to confirm:
            </p>
            <input
              type="text"
              className="w-full bg-surface text-white text-sm rounded px-3 py-2 border border-border"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              autoFocus
            />
          </div>
        )}

        <div className="flex gap-2 justify-end">
          <button
            onClick={() => { setInput(''); onCancel(); }}
            className="px-4 py-2 text-sm text-muted hover:text-white bg-surface-lighter rounded"
          >
            Cancel
          </button>
          <button
            onClick={() => { setInput(''); onConfirm(); }}
            disabled={!canConfirm}
            className={`px-4 py-2 text-sm rounded font-medium disabled:opacity-40 ${
              danger
                ? 'bg-danger/20 text-danger hover:bg-danger/30'
                : 'bg-accent/20 text-accent-light hover:bg-accent/30'
            }`}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
