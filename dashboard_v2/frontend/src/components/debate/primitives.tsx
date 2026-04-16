import { useState } from 'react';
import MarkdownLite from './markdownLite';

const EXPAND_THRESHOLD = 800;

export function ExpandableText({ text, threshold = EXPAND_THRESHOLD }: { text: string; threshold?: number }) {
  const [expanded, setExpanded] = useState(false);
  const long = text.length > threshold;
  const shown = !long || expanded ? text : `${text.slice(0, threshold).trimEnd()}…`;
  return (
    <div>
      <MarkdownLite text={shown} />
      {long && (
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="mt-2 text-[11px] font-medium text-accent-light hover:text-accent"
        >
          {expanded ? 'Show less' : 'Show more'}
        </button>
      )}
    </div>
  );
}

export function ConfidenceBar({ value }: { value: number }) {
  const pct = Math.max(0, Math.min(1, value));
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 flex-1 rounded bg-surface overflow-hidden">
        <div className="h-full bg-accent" style={{ width: `${pct * 100}%` }} />
      </div>
      <span className="text-[11px] font-mono text-muted tabular-nums">
        {(pct * 100).toFixed(0)}%
      </span>
    </div>
  );
}

export function PillRow({
  label,
  items,
  tone,
}: {
  label: string;
  items: string[];
  tone: 'success' | 'warning' | 'muted';
}) {
  if (!items.length) return null;
  const toneClass =
    tone === 'success'
      ? 'bg-success/15 text-success'
      : tone === 'warning'
        ? 'bg-warning/15 text-warning'
        : 'bg-surface-lighter text-muted';
  return (
    <div>
      <p className="text-[11px] uppercase tracking-[0.18em] text-muted mb-1.5">{label}</p>
      <div className="flex flex-wrap gap-1.5">
        {items.map((item, i) => (
          <span key={i} className={`rounded px-2 py-0.5 text-[11px] ${toneClass}`}>
            {item}
          </span>
        ))}
      </div>
    </div>
  );
}

export function JsonBlock({ value, maxHeight = '16rem' }: { value: unknown; maxHeight?: string }) {
  let text: string;
  try {
    text = typeof value === 'string' ? value : JSON.stringify(value, null, 2);
  } catch {
    text = String(value);
  }
  return (
    <pre
      className="mt-1 p-2 bg-surface rounded text-[11px] text-muted font-mono overflow-auto"
      style={{ maxHeight }}
    >
      {text}
    </pre>
  );
}

export function SectionLabel({ children }: { children: React.ReactNode }) {
  return <p className="text-[11px] uppercase tracking-[0.18em] text-muted mb-1.5">{children}</p>;
}

