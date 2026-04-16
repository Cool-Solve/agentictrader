import type { ReactNode } from 'react';
import { Link } from 'react-router';
import StatusBadge from './StatusBadge';
import type { FlowEvent, LineageData } from '../types';

const EXECUTION_LABELS: Record<string, string> = {
  pending: 'Waiting',
  decision_ready: 'Decision Ready',
  submitted: 'Order Submitted',
  open: 'Open Position',
  closed: 'Closed',
  vetoed: 'Vetoed',
  hold: 'Hold',
  debate_limit: 'Debate Limit Reached',
};

const TRIGGER_TITLES: Record<string, string> = {
  triggered: 'Trigger recorded',
  awaiting_analysis: 'Awaiting analysis',
  watchlist_miss: 'No watchlist trigger',
  not_eligible: 'No auto-trigger',
  pending: 'Trigger pending',
};

function formatTime(value: string | null | undefined) {
  if (!value) return 'Unknown time';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    day: '2-digit',
    month: 'short',
  });
}

function formatMoney(value: unknown) {
  const num = Number(value ?? 0);
  if (!Number.isFinite(num)) return 'Rs 0.00';
  return `Rs ${num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function formatConfidence(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value)) return 'N/A';
  return `${Math.round(value * 100)}%`;
}

function shorten(value: unknown, limit = 110) {
  const text = typeof value === 'string' ? value.trim().replace(/\s+/g, ' ') : '';
  if (!text) return 'Not available.';
  if (text.length <= limit) return text;
  return `${text.slice(0, limit - 3).trimEnd()}...`;
}

function TradeLine({
  label,
  trade,
  notional,
}: {
  label: string;
  trade: Record<string, unknown> | null;
  notional: number | null;
}) {
  if (!trade) return null;

  return (
    <div className="text-xs text-muted">
      <span className="text-white">{label}:</span>{' '}
      {String(trade.side ?? '-')} {String(trade.quantity ?? '-')} @ {formatMoney(trade.price)}{' '}
      <span className="opacity-70">({formatMoney(notional)})</span>
    </div>
  );
}

function StageCard({
  label,
  title,
  badge,
  lines,
  linkTo,
  linkLabel,
}: {
  label: string;
  title: string;
  badge?: ReactNode;
  lines: string[];
  linkTo?: string;
  linkLabel?: string;
}) {
  return (
    <div className="bg-surface-light rounded-lg border border-border p-3 min-h-[12rem]">
      <p className="text-[11px] uppercase tracking-[0.18em] text-muted mb-2">{label}</p>
      {badge ? <div className="mb-2">{badge}</div> : <div className="mb-2 h-6" />}
      <p className="text-sm font-semibold text-white mb-2">{title}</p>
      <div className="space-y-1.5">
        {lines.map((line) => (
          <p key={line} className="text-xs text-muted">
            {line}
          </p>
        ))}
      </div>
      {linkTo && linkLabel ? (
        <Link to={linkTo} className="inline-flex mt-3 text-xs text-accent-light hover:underline">
          {linkLabel}
        </Link>
      ) : null}
    </div>
  );
}

function FlowEventTrail({ events }: { events: FlowEvent[] }) {
  return (
    <div className="bg-surface-light rounded-lg border border-border p-4">
      <div className="flex items-center justify-between gap-3 mb-3">
        <h3 className="text-sm font-medium text-white">Flow Event Trail</h3>
        <span className="text-xs text-muted">{events.length} linked events</span>
      </div>
      {events.length === 0 ? (
        <p className="text-sm text-muted">No linked flow events yet.</p>
      ) : (
        <div className="space-y-2">
          {events.map((event) => (
            <div
              key={`${event.event_type}-${event.time}-${event.trade_id ?? 'none'}`}
              className="flex flex-wrap items-center gap-2 rounded-md border border-border/60 px-3 py-2"
            >
              <span className="w-32 shrink-0 text-xs text-muted">{formatTime(event.time)}</span>
              {event.level ? <StatusBadge status={event.level} /> : null}
              <span className="text-xs font-medium text-white">{event.event_type}</span>
              <span className="text-xs text-muted flex-1 min-w-[12rem]">{event.summary}</span>
              {event.trade_id ? <span className="text-[11px] text-accent-light">trade {event.trade_id}</span> : null}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function LineageFlow({ data }: { data: LineageData }) {
  const { flow } = data;
  const headline = flow.headline;
  const trigger = flow.trigger;
  const debate = flow.debate;
  const decision = flow.decision;
  const execution = flow.execution;
  const triggerTitle =
    trigger?.event_id && trigger.kind
      ? `${trigger.kind} trigger`
      : TRIGGER_TITLES[trigger?.status ?? ''] ?? 'No trigger yet';
  const triggerPrimaryLine = trigger?.event_id
    ? `Triggered at ${formatTime(trigger.triggered_at)}`
    : trigger?.reason ?? 'Still waiting in the pipeline.';
  const triggerDetailLine =
    trigger && Object.keys(trigger.details).length > 0
      ? `Details: ${shorten(JSON.stringify(trigger.details), 88)}`
      : 'No extra trigger details recorded.';
  const debateTitle =
    debate?.debate_id
      ?? (execution.status === 'debate_limit'
        ? 'Skipped before debate start'
        : trigger?.status === 'pending'
          ? 'Debate pending'
          : 'No debate linked yet');
  const debatePendingLine =
    execution.status === 'debate_limit'
      ? execution.reason
      : trigger?.status === 'pending'
        ? (trigger.reason ?? 'Brief is eligible — waiting for orchestrator to create trigger.')
        : 'No debate has started for this chain.';
  const debateTranscriptLine =
    execution.status === 'debate_limit'
      ? 'No debate transcript is available because the daily debate limit blocked this run.'
      : 'No debate transcript available.';

  return (
    <div className="space-y-3">
      <div className="bg-surface-light rounded-lg border border-border p-4">
        <h3 className="text-sm font-medium text-white">Flow</h3>
        <p className="text-xs text-muted mt-1">
          This ties one headline to the trigger it created, the debate that ran, the decision it produced, and the trade that actually hit the ledger.
        </p>
      </div>

      <div className="flex flex-col gap-2 xl:flex-row xl:items-stretch">
        <StageCard
          label="News"
          title={headline.title ?? 'No headline linked yet'}
          badge={headline.direction ? <StatusBadge status={headline.direction} /> : undefined}
          lines={[
            `${headline.source ?? 'unknown source'} · ${formatTime(headline.fetched_at)}`,
            `Symbol(s): ${(headline.tickers.length > 0 ? headline.tickers : headline.symbol ? [headline.symbol] : ['Not detected yet']).join(', ')}`,
            `Type: ${headline.event_type ?? 'unknown'} · Sensitivity: ${headline.time_sensitivity ?? 'unknown'}`,
          ]}
          linkTo={headline.headline_id ? `/lineage?headline_id=${headline.headline_id}` : undefined}
          linkLabel={headline.headline_id ? 'Open this chain' : undefined}
        />

        <div className="hidden xl:flex items-center text-muted text-xl px-1">→</div>

        <StageCard
          label="Trigger"
          title={triggerTitle}
          lines={[
            triggerPrimaryLine,
            `Symbol: ${trigger?.symbol ?? headline.symbol ?? 'Unknown'}`,
            triggerDetailLine,
          ]}
        />

        <div className="hidden xl:flex items-center text-muted text-xl px-1">→</div>

        <StageCard
          label="Debate"
          title={debateTitle}
          lines={[
            debate ? `Started ${formatTime(debate.started_at)}` : debatePendingLine,
            debate ? `Turns: ${debate.transcript_count} · Tool calls: ${debate.tool_call_count}` : debateTranscriptLine,
            `Triggered by: ${debate?.triggered_by ?? trigger?.kind ?? 'Unknown'}`,
          ]}
          linkTo={debate?.debate_id ? `/debates/${debate.debate_id}` : undefined}
          linkLabel={debate?.debate_id ? 'Open debate detail' : undefined}
        />

        <div className="hidden xl:flex items-center text-muted text-xl px-1">→</div>

        <StageCard
          label="Decision"
          title={decision ? `${decision.action ?? 'Decision'} ${decision.quantity ?? 0}` : 'No decision yet'}
          badge={decision?.action ? <StatusBadge status={decision.action} /> : undefined}
          lines={[
            decision ? `Planned ${decision.quantity ?? 0} @ ${formatMoney(decision.entry_price)}` : 'No trade plan yet.',
            decision ? `Planned notional: ${formatMoney(decision.planned_notional)}` : 'No notional recorded.',
            decision ? `Confidence: ${formatConfidence(decision.confidence)}` : 'Confidence unavailable.',
            shorten(decision?.reasoning),
          ]}
        />

        <div className="hidden xl:flex items-center text-muted text-xl px-1">→</div>

        <StageCard
          label="Execution"
          title={EXECUTION_LABELS[execution.status] ?? execution.status}
          badge={<StatusBadge status={execution.status} />}
          lines={[
            execution.reason,
            `Ledger rows: ${execution.trade_count} · Remaining qty: ${execution.remaining_quantity}`,
            execution.trade_id ? `Last trade id: ${execution.trade_id}` : 'No trade row linked yet.',
          ]}
          linkTo={data.debate_id ? `/timeline?debate_id=${data.debate_id}` : undefined}
          linkLabel={data.debate_id ? 'Open filtered timeline' : undefined}
        />
      </div>

      <div className="grid gap-3 lg:grid-cols-2">
        <div className="bg-surface-light rounded-lg border border-border p-4">
          <h3 className="text-sm font-medium text-white mb-3">Execution Detail</h3>
          <div className="space-y-2">
            <TradeLine label="Entry" trade={execution.entry_trade} notional={execution.entry_notional} />
            <TradeLine label="Latest" trade={execution.latest_trade} notional={execution.latest_notional} />
            {execution.veto ? (
              <p className="text-xs text-warning">Veto: {shorten(JSON.stringify(execution.veto), 120)}</p>
            ) : null}
            {!execution.entry_trade && !execution.latest_trade && !execution.veto ? (
              <p className="text-xs text-muted">No execution rows recorded yet.</p>
            ) : null}
          </div>
        </div>

        <div className="bg-surface-light rounded-lg border border-border p-4">
          <h3 className="text-sm font-medium text-white mb-3">Quick Links</h3>
          <div className="flex flex-wrap gap-2 text-xs">
            {headline.headline_id ? (
              <Link to={`/lineage?headline_id=${headline.headline_id}`} className="rounded border border-border px-2 py-1 text-accent-light hover:bg-surface-lighter/60">
                Headline lineage
              </Link>
            ) : null}
            {debate?.debate_id ? (
              <Link to={`/debates/${debate.debate_id}`} className="rounded border border-border px-2 py-1 text-accent-light hover:bg-surface-lighter/60">
                Debate detail
              </Link>
            ) : null}
            {data.debate_id ? (
              <Link to={`/timeline?debate_id=${data.debate_id}`} className="rounded border border-border px-2 py-1 text-accent-light hover:bg-surface-lighter/60">
                Timeline
              </Link>
            ) : null}
          </div>
        </div>
      </div>

      <FlowEventTrail events={data.flow_events} />
    </div>
  );
}
