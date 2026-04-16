import type { ErrorEntry } from '../errorAggregator';
import { JsonBlock } from '../primitives';
import { formatIST } from '../format';

const LAYER_LABELS: Record<ErrorEntry['layer'], string> = {
  debate: 'Debate',
  stage: 'Stage',
  tool: 'Tool',
  event: 'Event',
  risk: 'Risk',
};

function severityClass(s: ErrorEntry['severity']): string {
  return s === 'error'
    ? 'border-danger/40 bg-danger/5'
    : 'border-warning/40 bg-warning/5';
}

function layerChip(layer: ErrorEntry['layer']): string {
  switch (layer) {
    case 'debate':
      return 'bg-danger/15 text-danger';
    case 'stage':
      return 'bg-warning/15 text-warning';
    case 'tool':
      return 'bg-accent/15 text-accent-light';
    case 'event':
      return 'bg-surface-lighter text-muted';
    case 'risk':
      return 'bg-danger/15 text-danger';
  }
}

export default function ErrorsTab({
  errors,
  onJump,
}: {
  errors: ErrorEntry[];
  onJump: (tab: string) => void;
}) {
  if (errors.length === 0) {
    return (
      <div className="bg-surface-light rounded-lg border border-border p-6 text-center">
        <p className="text-sm text-success">No errors detected.</p>
        <p className="text-xs text-muted mt-1">
          The debate completed cleanly at every layer (debate, stages, tools, events, risk).
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <p className="text-xs text-muted">
        {errors.length} issue{errors.length === 1 ? '' : 's'} across {new Set(errors.map((e) => e.layer)).size} layer
        {new Set(errors.map((e) => e.layer)).size === 1 ? '' : 's'}. Click "Jump to source" to investigate.
      </p>
      {errors.map((err) => (
        <div
          key={err.id}
          className={`rounded-lg border p-3 ${severityClass(err.severity)}`}
        >
          <div className="flex flex-wrap items-center gap-2 mb-1">
            <span className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${layerChip(err.layer)}`}>
              {LAYER_LABELS[err.layer]}
            </span>
            <span className="text-sm font-medium text-white">{err.title}</span>
            <span
              className={`text-[10px] uppercase tracking-[0.18em] ${
                err.severity === 'error' ? 'text-danger' : 'text-warning'
              }`}
            >
              {err.severity}
            </span>
            {err.occurredAt && (
              <span className="ml-auto text-[10px] text-muted">{formatIST(err.occurredAt)}</span>
            )}
          </div>
          <p className="text-xs text-muted">{err.message}</p>
          {err.detail != null && (
            <details className="mt-2 text-[11px]">
              <summary className="cursor-pointer text-muted hover:text-white">Details</summary>
              <JsonBlock value={err.detail} maxHeight="12rem" />
            </details>
          )}
          <div className="mt-2">
            <button
              type="button"
              onClick={() => onJump(err.sourceTab)}
              className="text-[11px] text-accent-light hover:text-accent"
            >
              Jump to {err.sourceTab} →
            </button>
          </div>
        </div>
      ))}
    </div>
  );
}
