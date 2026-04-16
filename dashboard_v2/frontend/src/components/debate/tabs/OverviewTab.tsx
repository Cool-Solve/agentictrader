import type { DebateDetail, TradeDecisionView } from '../../../types';
import StatusBadge from '../../StatusBadge';
import { ExpandableText } from '../primitives';


function coerceString(v: unknown): string | undefined {
  return typeof v === 'string' && v ? v : undefined;
}

function formatStatusLabel(value: string) {
  return value
    .split(/[_\s]+/)
    .filter((p) => p.length > 0)
    .map((p) => `${p[0].toUpperCase()}${p.slice(1).toLowerCase()}`)
    .join(' ');
}

interface QuickLink {
  label: string;
  count: number;
  tone: 'error' | 'warning' | 'accent' | 'muted';
  tab: string;
}

export default function OverviewTab({
  detail,
  quickLinks,
  onJump,
}: {
  detail: DebateDetail;
  quickLinks: QuickLink[];
  onJump: (tab: string) => void;
}) {
  const { summary, payload } = detail;
  const payloadRec = payload as Record<string, unknown>;
  const decision = (payload.decision ?? {}) as Partial<TradeDecisionView>;
  const toolCalls = Array.isArray(detail.tool_calls) ? detail.tool_calls : [];
  const transcript = Array.isArray(payload.transcript) ? payload.transcript : [];

  const rawDecisionAction = typeof decision.action === 'string' ? decision.action : null;
  const decisionDisplayAction = summary.decision_label ?? rawDecisionAction;

  const execStatus =
    summary.execution_status ??
    coerceString(payloadRec.execution_status) ??
    coerceString(payloadRec.status);
  const execReason =
    summary.execution_reason ??
    coerceString(payloadRec.reason) ??
    coerceString(payloadRec.failure_reason) ??
    coerceString(payloadRec.last_error);
  const execLabel = execStatus ? formatStatusLabel(execStatus) : null;
  const showExec =
    execLabel != null && execLabel.toLowerCase() !== (decisionDisplayAction ?? '').toLowerCase();

  const status = coerceString(payload.status) ?? null;
  const failureReason = coerceString(payload.failure_reason) ?? null;

  const showInterrupted =
    (status != null && status !== 'completed') || (transcript.length === 0 && toolCalls.length > 0);

  let bannerTone: 'danger' | 'warning' | 'accent' = 'warning';
  if (status === 'failed') bannerTone = 'danger';
  else if (status === 'running') bannerTone = 'accent';
  else if (status === 'cancelled') bannerTone = 'warning';

  const bannerColor =
    bannerTone === 'danger'
      ? 'border-danger/40 bg-danger/5'
      : bannerTone === 'accent'
        ? 'border-accent/40 bg-accent/5'
        : 'border-warning/40 bg-warning/5';

  const interruptedMessage =
    failureReason ||
    (transcript.length === 0 && toolCalls.length > 0
      ? 'Tool calls were recorded, but the debate never persisted any stage output. This usually means the run was interrupted after tool execution.'
      : status === 'running'
        ? 'Debate is still in progress. Results will appear as stages complete.'
        : 'This debate ended before every stage wrote output.');

  const toneChip = (tone: QuickLink['tone']) => {
    switch (tone) {
      case 'error':
        return 'bg-danger/15 text-danger hover:bg-danger/25';
      case 'warning':
        return 'bg-warning/15 text-warning hover:bg-warning/25';
      case 'accent':
        return 'bg-accent/15 text-accent-light hover:bg-accent/25';
      default:
        return 'bg-surface-lighter text-muted hover:bg-surface';
    }
  };

  return (
    <div className="space-y-4">
      {showInterrupted && (
        <div className={`rounded-lg border p-4 ${bannerColor}`}>
          <p className="text-sm text-white">
            Debate status: <span className="font-medium capitalize">{status ?? 'incomplete'}</span>
          </p>
          <p className="text-xs text-muted mt-1">{interruptedMessage}</p>
        </div>
      )}

      {quickLinks.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {quickLinks.map((q) => (
            <button
              key={q.label}
              type="button"
              onClick={() => onJump(q.tab)}
              className={`rounded px-2.5 py-1 text-[11px] font-medium transition-colors ${toneChip(q.tone)}`}
            >
              {q.label}
              <span className="ml-1.5 font-mono opacity-80">{q.count}</span>
            </button>
          ))}
        </div>
      )}

      {Boolean(decision.action) && (
        <div className="bg-surface-light rounded-lg border border-border p-4">
          <h3 className="text-sm font-medium text-white mb-3">Decision</h3>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
            <div>
              <span className="text-xs text-muted">Action</span>
              <div className="mt-1">
                {decisionDisplayAction ? (
                  <StatusBadge status={decisionDisplayAction} />
                ) : (
                  <span className="text-white">{String(rawDecisionAction ?? 'Unknown')}</span>
                )}
              </div>
              {rawDecisionAction &&
                decisionDisplayAction &&
                rawDecisionAction !== decisionDisplayAction && (
                  <p className="text-[11px] text-muted mt-1">Raw model action: {rawDecisionAction}</p>
                )}
            </div>
            <div>
              <span className="text-xs text-muted">Confidence</span>
              <p className="text-white font-mono">
                {(Number(decision.confidence ?? 0) * 100).toFixed(0)}%
              </p>
            </div>
            <div>
              <span className="text-xs text-muted">Entry / SL / Target</span>
              <p className="text-white font-mono text-xs">
                {Number(decision.entry_price ?? 0).toFixed(2)} /{' '}
                {Number(decision.stop_loss ?? 0).toFixed(2)} /{' '}
                {Number(decision.target ?? 0).toFixed(2)}
              </p>
            </div>
            <div>
              <span className="text-xs text-muted">Quantity</span>
              <p className="text-white font-mono">{String(decision.quantity ?? '-')}</p>
            </div>
          </div>
          {Boolean(decision.reasoning) && (
            <div className="mt-3">
              <p className="text-[11px] uppercase tracking-[0.18em] text-muted mb-1.5">Reasoning</p>
              <ExpandableText text={String(decision.reasoning)} />
            </div>
          )}
        </div>
      )}

      {execStatus && (
        <div className="bg-surface-light rounded-lg border border-border p-4">
          <h3 className="text-sm font-medium text-white mb-2">Execution state</h3>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
            {showExec ? (
              <StatusBadge status={execStatus} label={execLabel ?? undefined} tip={execReason ?? undefined} />
            ) : (
              <StatusBadge status={execStatus} label={execLabel ?? undefined} />
            )}
            {execReason ? <span className="max-w-2xl">{execReason}</span> : null}
          </div>
        </div>
      )}
    </div>
  );
}
