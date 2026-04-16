import { useState } from 'react';
import type { DebateDetail } from '../../types';
import StatusBadge from '../StatusBadge';
import { formatIST } from './format';

function StatusPill({ status }: { status: string | null }) {
  if (!status) return null;
  const s = status.toLowerCase();
  const base = 'inline-flex items-center gap-1.5 px-2 py-0.5 rounded text-[11px] font-medium';
  if (s === 'completed') return <span className={`${base} bg-success/20 text-success`}>completed</span>;
  if (s === 'failed') return <span className={`${base} bg-danger/20 text-danger`}>failed</span>;
  if (s === 'cancelled') return <span className={`${base} bg-surface-lighter text-muted`}>cancelled</span>;
  if (s === 'running') {
    return (
      <span className={`${base} bg-accent/20 text-accent-light`}>
        <span className="relative flex h-1.5 w-1.5">
          <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-accent-light opacity-60" />
          <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-accent-light" />
        </span>
        running
      </span>
    );
  }
  return <span className={`${base} bg-surface-lighter text-muted`}>{s}</span>;
}

function formatStatusLabel(value: string) {
  return value
    .split(/[_\s]+/)
    .filter((p) => p.length > 0)
    .map((p) => `${p[0].toUpperCase()}${p.slice(1).toLowerCase()}`)
    .join(' ');
}

function coerceString(v: unknown): string | undefined {
  return typeof v === 'string' && v ? v : undefined;
}

export default function DebateHeader({ detail, isLive }: { detail: DebateDetail; isLive?: boolean }) {
  const { summary, payload } = detail;
  const transcript = Array.isArray(payload.transcript) ? payload.transcript : [];
  const payloadRec = payload as Record<string, unknown>;
  const status = coerceString(payload.status) ?? null;
  const triggeredBy = coerceString(payloadRec.triggered_by);
  const decisionLabel = summary.decision_label ?? summary.decision_action;
  const execStatus =
    summary.execution_status ??
    coerceString(payloadRec.execution_status) ??
    coerceString(payloadRec.status);
  const execReason =
    summary.execution_reason ??
    coerceString(payloadRec.reason) ??
    coerceString(payloadRec.failure_reason);
  const execLabel = execStatus ? formatStatusLabel(execStatus) : null;
  const showExec =
    execLabel != null && execLabel.toLowerCase() !== (decisionLabel ?? '').toLowerCase();

  const models = Array.from(
    new Set(transcript.map((t) => t.model).filter((m): m is string => !!m)),
  );

  const [copied, setCopied] = useState(false);
  const onCopy = async () => {
    try {
      await navigator.clipboard.writeText(summary.debate_id);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      // ignore
    }
  };

  return (
    <div className="bg-surface-light rounded-lg border border-border p-4 mb-4">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h2 className="text-lg font-semibold text-white">{summary.symbol}</h2>
        <StatusPill status={status} />
        {decisionLabel && <StatusBadge status={decisionLabel} />}
        {showExec && execStatus && (
          <StatusBadge status={execStatus} label={execLabel ?? undefined} tip={execReason ?? undefined} />
        )}
        {triggeredBy && (
          <span className="inline-flex items-center gap-1 text-[11px] text-muted">
            <span className="uppercase tracking-[0.18em]">Trigger</span>
            <StatusBadge status={triggeredBy} label={triggeredBy} />
          </span>
        )}
        {isLive && (
          <span className="inline-flex items-center gap-1.5 text-[11px] text-accent-light">
            <span className="relative flex h-1.5 w-1.5">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-accent-light opacity-60" />
              <span className="relative inline-flex rounded-full h-1.5 w-1.5 bg-accent-light" />
            </span>
            live
          </span>
        )}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-muted">
        <button
          type="button"
          onClick={onCopy}
          title="Copy debate id"
          className="font-mono text-muted hover:text-white transition-colors"
        >
          {summary.debate_id}
          <span className="ml-1.5 text-[10px]">{copied ? 'copied' : '⧉'}</span>
        </button>
        <span>·</span>
        <span>{formatIST(summary.created_at)} IST</span>
        {models.length > 0 && (
          <>
            <span>·</span>
            <span className="flex flex-wrap items-center gap-1">
              <span className="uppercase tracking-[0.18em]">Models</span>
              {models.map((m) => (
                <span
                  key={m}
                  className="rounded bg-surface px-1.5 py-0.5 font-mono text-[10px] text-muted"
                >
                  {m}
                </span>
              ))}
            </span>
          </>
        )}
      </div>
    </div>
  );
}
