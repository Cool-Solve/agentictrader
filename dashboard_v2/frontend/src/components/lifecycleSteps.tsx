import type { ReactNode } from 'react';
import { Link } from 'react-router';
import type { AnalysisRun, LineageData, SystemEvent } from '../types';
import {
  computePipelineStages,
  findActiveInFlightStage,
  type PipelineInput,
} from './pipelineStages';

export type StepStatus = 'ok' | 'error' | 'warning' | 'muted' | 'info';

export interface TimelineStepData {
  key: string;
  status: StepStatus;
  title: string;
  subtitle?: string | null;
  timestamp?: string | null;
  latencyMs?: number | null;
  details?: ReactNode;
  badge?: string | null;
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' ? (value as Record<string, unknown>) : {};
}

function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .map((item) => (typeof item === 'string' ? item.trim() : String(item ?? '').trim()))
    .filter(Boolean);
}

function formatTimestamp(value: string | null | undefined): string {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function formatMoney(value: unknown): string {
  const num = Number(value ?? 0);
  if (!Number.isFinite(num)) return 'Rs 0.00';
  return `Rs ${num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function shorten(value: unknown, max = 180): string {
  const str = String(value ?? '').trim();
  if (!str) return '';
  if (str.length <= max) return str;
  return `${str.slice(0, max - 1).trimEnd()}…`;
}

// eslint-disable-next-line react-refresh/only-export-components
function DetailRow({ label, value }: { label: string; value: ReactNode }) {
  if (value === null || value === undefined || value === '') return null;
  return (
    <div className="flex gap-2 text-xs">
      <span className="text-muted min-w-[7rem] uppercase tracking-wide">{label}</span>
      <span className="text-white break-words flex-1">{value}</span>
    </div>
  );
}

function buildGroqStep(run: AnalysisRun): TimelineStepData {
  const output = asRecord(run.output_payload);
  const matched = asStringArray(output.matched_symbols);
  const signed = output.signed_score;
  const summary = String(output.summary ?? '').trim();
  const rejection = String(output.rejection_reason ?? '').trim();

  const status: StepStatus =
    run.status === 'accepted' ? 'ok' : run.status === 'error' ? 'error' : 'warning';

  const subtitleParts: string[] = [];
  if (summary) subtitleParts.push(summary);
  else if (rejection) subtitleParts.push(rejection);
  const chips: string[] = [];
  if (typeof signed === 'number' && Number.isFinite(signed)) {
    chips.push(`score ${signed >= 0 ? '+' : ''}${signed.toFixed(2)}`);
  }
  if (matched.length) chips.push(`${matched.length} match${matched.length === 1 ? '' : 'es'}`);
  const subtitle = [...subtitleParts, chips.join(' · ')].filter(Boolean).join(' — ');

  return {
    key: `groq-${run.id}`,
    status,
    title: `GROQ gate: ${run.status}`,
    subtitle: shorten(subtitle, 200),
    timestamp: run.created_at,
    latencyMs: run.latency_ms,
    badge: run.status,
    details: (
      <div className="space-y-1">
        <DetailRow label="Model" value={run.model} />
        <DetailRow label="Label" value={output.label ? String(output.label) : null} />
        <DetailRow
          label="Signed score"
          value={
            typeof signed === 'number' && Number.isFinite(signed)
              ? `${signed >= 0 ? '+' : ''}${signed.toFixed(3)}`
              : null
          }
        />
        <DetailRow
          label="Matched"
          value={matched.length ? matched.join(', ') : <span className="text-muted">none</span>}
        />
        <DetailRow label="Industries" value={asStringArray(output.industries).join(', ') || null} />
        <DetailRow label="Summary" value={summary || null} />
        <DetailRow label="Rejection" value={rejection || null} />
      </div>
    ),
  };
}

function buildGeminiStep(run: AnalysisRun): TimelineStepData {
  const output = asRecord(run.output_payload);
  const eventType = String(output.event_type ?? '').trim();
  const direction = String(output.direction ?? '').trim();
  const magnitude = output.magnitude;
  const timeSensitivity = String(output.time_sensitivity ?? '').trim();
  const rationale = String(output.rationale ?? '').trim();
  const counter = String(output.counter_considerations ?? '').trim();
  const errorMsg = String(output.error ?? output.error_message ?? '').trim();
  const tickers = asStringArray(output.tickers);

  const isError = run.status === 'error' || !!errorMsg;
  const status: StepStatus = isError
    ? 'error'
    : run.status === 'accepted' || run.status === 'completed' || run.status === 'ok'
    ? 'ok'
    : 'warning';

  const titleBits: string[] = [];
  if (eventType) titleBits.push(eventType);
  if (direction) titleBits.push(direction);
  const title = isError
    ? 'Gemini analysis: error'
    : titleBits.length
    ? `Gemini analysis: ${titleBits.join(' · ')}`
    : 'Gemini analysis';

  const subtitle = isError ? errorMsg || 'Analysis failed' : shorten(rationale, 200);

  return {
    key: `gemini-${run.id}`,
    status,
    title,
    subtitle,
    timestamp: run.created_at,
    latencyMs: run.latency_ms,
    badge: direction || run.status,
    details: (
      <div className="space-y-1">
        <DetailRow label="Model" value={run.model} />
        <DetailRow label="Event" value={eventType || null} />
        <DetailRow label="Direction" value={direction || null} />
        <DetailRow
          label="Magnitude"
          value={typeof magnitude === 'number' ? `${magnitude}/5` : null}
        />
        <DetailRow label="Time sensitivity" value={timeSensitivity || null} />
        <DetailRow label="Tickers" value={tickers.join(', ') || null} />
        <DetailRow label="Rationale" value={rationale || null} />
        <DetailRow label="Counter" value={counter || null} />
        <DetailRow label="Error" value={errorMsg || null} />
      </div>
    ),
  };
}

function buildFinbertStep(run: AnalysisRun): TimelineStepData {
  const output = asRecord(run.output_payload);
  const matched = asStringArray(output.matched_symbols);
  const status: StepStatus =
    run.status === 'accepted' ? 'ok' : run.status === 'error' ? 'error' : 'warning';
  return {
    key: `finbert-${run.id}`,
    status,
    title: `FinBERT filter: ${run.status}`,
    subtitle: matched.length
      ? `Matched ${matched.join(', ')}`
      : String(output.summary ?? '') || undefined,
    timestamp: run.created_at,
    latencyMs: run.latency_ms,
    badge: run.status,
    details: (
      <div className="space-y-1">
        <DetailRow label="Model" value={run.model} />
        <DetailRow label="Matched" value={matched.join(', ') || null} />
      </div>
    ),
  };
}

export function lineageToPipelineInput(data: LineageData): PipelineInput {
  const headline = asRecord(data.raw_headline);
  const source = typeof headline.source === 'string' ? (headline.source as string) : null;

  const triggerEvent = data.trigger_event;
  const triggerPayload = triggerEvent ? asRecord(triggerEvent.payload) : {};
  const trigger = triggerEvent
    ? {
        symbol: triggerEvent.symbol ?? null,
        kind: typeof triggerPayload.kind === 'string' ? (triggerPayload.kind as string) : null,
        cluster_size: typeof triggerPayload.cluster_size === 'number' ? (triggerPayload.cluster_size as number) : undefined,
      }
    : null;

  const debatePayload = data.debate ? asRecord(data.debate) : null;
  const decision = debatePayload ? asRecord(debatePayload.decision) : {};
  const flowDecision = data.flow?.decision ?? null;
  const flowDebate = data.flow?.debate ?? null;
  const decisionAction =
    (typeof decision.action === 'string' ? (decision.action as string) : null) ??
    flowDecision?.action ??
    null;
  const decisionLabel = flowDecision?.display_action ?? decisionAction ?? null;
  const debate = debatePayload
    ? {
        decision_label: decisionLabel,
        decision_action: decisionAction,
        confidence:
          typeof decision.confidence === 'number'
            ? (decision.confidence as number)
            : flowDecision?.confidence ?? null,
        debate_id: flowDebate?.debate_id ?? null,
      }
    : null;

  const flowExecution = data.flow?.execution ?? null;
  const entryTrade = flowExecution?.entry_trade ? asRecord(flowExecution.entry_trade) : {};
  const execution = flowExecution
    ? {
        status: flowExecution.status,
        side: typeof entryTrade.side === 'string' ? (entryTrade.side as string) : null,
        quantity:
          flowExecution.entry_fill_qty ??
          (typeof entryTrade.quantity === 'number' ? (entryTrade.quantity as number) : null),
      }
    : null;

  return {
    source,
    analysis_runs: data.analysis_runs ?? [],
    brief: data.brief ?? null,
    trigger,
    debate,
    execution,
  };
}

export interface DebateSkipInfo {
  reason: string;
  isPending: boolean;
}

export function deriveDebateSkipReason(data: LineageData): DebateSkipInfo | null {
  if (data.trigger_event) return null;

  const events = data.events ?? [];
  const limitAlert = events.find((event) => {
    if (event.event_type !== 'alert') return false;
    const payload = asRecord(event.payload);
    const reason = String(payload.reason ?? '');
    return /debate[_ ]limit/i.test(reason);
  });
  if (limitAlert) return { reason: 'Daily debate limit reached', isPending: false };

  if (!data.brief) {
    const groq = data.analysis_runs.find((run) => run.stage === 'groq_gate');
    if (groq?.status === 'rejected') return { reason: 'Filtered by GROQ gate', isPending: false };
    if (groq?.status === 'error') return { reason: 'GROQ gate errored', isPending: false };
    // Otherwise the headline is still in flight (gate accepted but deep-pass /
    // brief not yet stored, or gate not yet run). The caller renders an
    // in-flight indicator instead of a "skipped" framing.
    return null;
  }

  const brief = asRecord(data.brief);
  const ts = String(brief.time_sensitivity ?? '').toLowerCase();
  if (ts && !['immediate', 'intraday'].includes(ts)) {
    return { reason: `Not time-sensitive (${ts})`, isPending: false };
  }

  const tickers = asStringArray(brief.tickers);
  if (tickers.length === 0) return { reason: 'No tradable watchlist match', isPending: false };

  const untradable =
    (brief as { untradable?: unknown }).untradable || asRecord(brief.payload).untradable;
  if (untradable) return { reason: 'Marked untradable', isPending: false };

  return { reason: 'Awaiting trigger', isPending: true };
}

export function buildTimelineSteps(
  data: LineageData,
  debateSkipReason: DebateSkipInfo | null,
): TimelineStepData[] {
  const steps: TimelineStepData[] = [];
  const rawHeadline = asRecord(data.raw_headline);
  const events = data.events ?? [];

  if (data.raw_headline) {
    steps.push({
      key: 'ingested',
      status: 'info',
      title: 'News ingested',
      subtitle: String(rawHeadline.source ?? '') || 'unknown source',
      timestamp: String(rawHeadline.fetched_at ?? '') || null,
      details: (
        <div className="space-y-1">
          <DetailRow label="Source" value={String(rawHeadline.source ?? '') || null} />
          <DetailRow
            label="Processed"
            value={
              rawHeadline.processed_at ? formatTimestamp(String(rawHeadline.processed_at)) : null
            }
          />
          <DetailRow
            label="URL"
            value={
              rawHeadline.url ? (
                <a
                  href={String(rawHeadline.url)}
                  target="_blank"
                  rel="noreferrer"
                  className="text-accent-light hover:underline break-all"
                >
                  {String(rawHeadline.url)}
                </a>
              ) : null
            }
          />
        </div>
      ),
    });
  }

  const runs = [...(data.analysis_runs ?? [])].sort((a, b) => {
    const ta = new Date(a.created_at).getTime() || 0;
    const tb = new Date(b.created_at).getTime() || 0;
    return ta - tb;
  });

  const groqRun = runs.find((run) => run.stage === 'groq_gate');
  const geminiRun = runs.find((run) => run.stage === 'gemini_deep_pass');
  const finbertRun = runs.find((run) => run.stage === 'finbert_filter');
  const seenRunIds = new Set<string>();

  if (finbertRun) {
    steps.push(buildFinbertStep(finbertRun));
    seenRunIds.add(finbertRun.id);
  }
  if (groqRun) {
    steps.push(buildGroqStep(groqRun));
    seenRunIds.add(groqRun.id);
  }
  if (geminiRun) {
    steps.push(buildGeminiStep(geminiRun));
    seenRunIds.add(geminiRun.id);
  }

  runs.forEach((run) => {
    if (seenRunIds.has(run.id)) return;
    if (run.status === 'error') {
      const output = asRecord(run.output_payload);
      const errorMsg = String(output.error ?? output.error_message ?? '').trim();
      steps.push({
        key: `err-${run.id}`,
        status: 'error',
        title: `Error in ${run.stage}`,
        subtitle: errorMsg || 'Stage failed',
        timestamp: run.created_at,
        badge: 'error',
      });
    }
  });

  const flowDebate = data.flow?.debate ?? null;
  const flowDecision = data.flow?.decision ?? null;
  const flowExecution = data.flow?.execution ?? null;
  const debatePayload = data.debate ? asRecord(data.debate) : null;

  if (data.trigger_event) {
    const trigger = data.trigger_event;
    const payload = asRecord(trigger.payload);
    steps.push({
      key: 'debate-triggered',
      status: 'info',
      title: 'Debate triggered',
      subtitle: `${trigger.event_type}${trigger.symbol ? ` for ${trigger.symbol}` : ''}`,
      timestamp: trigger.created_at,
      details: (
        <div className="space-y-1">
          <DetailRow label="Symbol" value={trigger.symbol || null} />
          <DetailRow label="Kind" value={String(payload.kind ?? '') || null} />
          <DetailRow label="Reason" value={String(payload.reason ?? '') || null} />
        </div>
      ),
    });
  } else if (debateSkipReason) {
    if (debateSkipReason.isPending) {
      const backendReason = data.flow?.trigger?.reason;
      steps.push({
        key: 'debate-pending',
        status: 'info',
        title: 'Debate pending — Awaiting trigger',
        subtitle: backendReason || 'This brief is eligible and awaiting orchestrator processing',
        timestamp: null,
      });
    } else {
      const isLimit = debateSkipReason.reason.toLowerCase().includes('limit');
      steps.push({
        key: 'debate-skipped',
        status: isLimit ? 'warning' : 'muted',
        title: `Debate skipped — ${debateSkipReason.reason}`,
        subtitle: 'Headline did not reach the debate stage',
        timestamp: null,
      });
    }
  } else if (!data.debate) {
    const inFlight = findActiveInFlightStage(computePipelineStages(lineageToPipelineInput(data)));
    if (inFlight) {
      steps.push({
        key: `inflight-${inFlight.key}`,
        status: 'info',
        title: `${inFlight.label}${inFlight.detail ? ` — ${inFlight.detail}` : ''}`,
        subtitle: 'Pipeline in flight',
        timestamp: null,
      });
    }
  }

  if (debatePayload && (flowDebate?.completed_at || debatePayload.status)) {
    const decision = asRecord(debatePayload.decision);
    const action = String(decision.action ?? flowDecision?.action ?? '').trim();
    const displayAction =
      String(flowDecision?.display_action ?? action ?? '').trim() || 'Completed';
    const confidence = decision.confidence;
    const reasoning = String(decision.reasoning ?? '').trim();
    const bull = String(debatePayload.bull_case ?? '').trim();
    const bear = String(debatePayload.bear_case ?? '').trim();
    const tradable = ['BUY', 'SELL', 'SHORT', 'COVER'].includes(String(action).toUpperCase());
    const debateStatus = String(debatePayload.status ?? '').toLowerCase();
    const isFailure = debateStatus && !['completed', 'complete', 'ok'].includes(debateStatus);
    const confPct =
      typeof confidence === 'number' && Number.isFinite(confidence)
        ? ` · ${Math.round(confidence * 100)}%`
        : '';

    const completedAt =
      flowDebate?.completed_at || String(debatePayload.created_at ?? '') || null;

    steps.push({
      key: 'debate-completed',
      status: isFailure ? 'warning' : tradable ? 'ok' : 'muted',
      title: `Debate completed: ${displayAction}${confPct}`,
      subtitle:
        shorten(reasoning, 200) || (isFailure ? String(debatePayload.failure_reason ?? '') : ''),
      timestamp: completedAt,
      badge: displayAction,
      details: (
        <div className="space-y-1">
          <DetailRow label="Bull case" value={shorten(bull, 300) || null} />
          <DetailRow label="Bear case" value={shorten(bear, 300) || null} />
          <DetailRow label="Reasoning" value={reasoning || null} />
          <DetailRow
            label="Quantity"
            value={decision.quantity != null ? String(decision.quantity) : null}
          />
          <DetailRow
            label="Entry"
            value={decision.entry_price != null ? formatMoney(decision.entry_price) : null}
          />
          <DetailRow
            label="Stop loss"
            value={decision.stop_loss != null ? formatMoney(decision.stop_loss) : null}
          />
          <DetailRow
            label="Target"
            value={decision.target != null ? formatMoney(decision.target) : null}
          />
          {flowDebate?.debate_id ? (
            <div className="pt-2">
              <Link
                to={`/debates/${flowDebate.debate_id}`}
                className="inline-block rounded border border-border px-3 py-1 text-xs text-accent-light hover:bg-surface-lighter"
              >
                View full debate →
              </Link>
            </div>
          ) : null}
        </div>
      ),
    });
  }

  const vetoEvents = events.filter((e) => e.event_type === 'risk_veto');
  const flowVeto = flowExecution?.veto ?? null;
  if (vetoEvents.length > 0 || flowVeto) {
    const vetoEvent: SystemEvent | undefined = vetoEvents[0];
    const vetoPayload = vetoEvent ? asRecord(vetoEvent.payload) : asRecord(flowVeto);
    const reasons = asStringArray(vetoPayload.reasons);
    const summary = String(vetoPayload.summary ?? '').trim();
    steps.push({
      key: `veto-${vetoEvent?.id ?? 'flow'}`,
      status: 'error',
      title: 'Risk veto',
      subtitle: summary || reasons[0] || 'Trade blocked by risk manager',
      timestamp: vetoEvent?.created_at ?? null,
      badge: 'vetoed',
      details: (
        <div className="space-y-1">
          <DetailRow label="Summary" value={summary || null} />
          <DetailRow label="Reasons" value={reasons.length ? reasons.join('; ') : null} />
          <DetailRow
            label="Portfolio risk"
            value={
              vetoPayload.portfolio_risk_pct != null
                ? `${Number(vetoPayload.portfolio_risk_pct).toFixed(2)}%`
                : null
            }
          />
          <DetailRow
            label="Correlations"
            value={asStringArray(vetoPayload.flagged_correlations).join(', ') || null}
          />
        </div>
      ),
    });
  }

  events
    .filter((e) => e.event_type === 'order_submitted')
    .forEach((event) => {
      const payload = asRecord(event.payload);
      const side = String(payload.side ?? '').toUpperCase();
      const qty = payload.quantity;
      const price = payload.price;
      const symbol = event.symbol ?? String(payload.symbol ?? '');
      steps.push({
        key: `order-${event.id}`,
        status: 'info',
        title: `Order submitted${side ? `: ${side}` : ''}${qty != null ? ` ${qty}` : ''}${
          symbol ? ` ${symbol}` : ''
        }${price != null ? ` @ ${formatMoney(price)}` : ''}`,
        subtitle: String(payload.note ?? payload.reason ?? '') || null,
        timestamp: event.created_at,
        badge: side || 'submitted',
      });
    });

  const trades = [...(data.trades ?? [])];
  trades.sort((a, b) => {
    const ta = new Date(String(asRecord(a).timestamp ?? '')).getTime() || 0;
    const tb = new Date(String(asRecord(b).timestamp ?? '')).getTime() || 0;
    return ta - tb;
  });
  trades.forEach((trade, index) => {
    const row = asRecord(trade);
    const side = String(row.side ?? '').toUpperCase();
    const qty = Number(row.quantity ?? 0);
    const price = Number(row.price ?? 0);
    const notional = qty * price;
    const isExit = /exit|cover|close/i.test(String(row.transaction_type ?? ''));
    steps.push({
      key: `trade-${row.id ?? index}`,
      status: 'ok',
      title: `${isExit ? 'Exit' : 'Filled'}: ${side} ${qty} @ ${formatMoney(price)}`,
      subtitle: `Notional ${formatMoney(notional)}${row.mode ? ` · ${row.mode}` : ''}`,
      timestamp: String(row.timestamp ?? '') || null,
      badge: side || 'filled',
      details: (
        <div className="space-y-1">
          <DetailRow label="Trade ID" value={String(row.id ?? '') || null} />
          <DetailRow label="Symbol" value={String(row.symbol ?? '') || null} />
          <DetailRow label="Mode" value={String(row.mode ?? '') || null} />
          <DetailRow
            label="Brokerage"
            value={row.brokerage != null ? formatMoney(row.brokerage) : null}
          />
        </div>
      ),
    });
  });

  const coveredEventIds = new Set<string>(
    events
      .filter(
        (e) =>
          e.event_type === 'risk_veto' ||
          e.event_type === 'order_submitted' ||
          e.event_type === 'fill' ||
          e.event_type === 'exit',
      )
      .map((e) => e.id),
  );
  events
    .filter((e) => e.level === 'error' && !coveredEventIds.has(e.id))
    .forEach((event) => {
      const payload = asRecord(event.payload);
      steps.push({
        key: `event-err-${event.id}`,
        status: 'error',
        title: `Error: ${event.event_type}`,
        subtitle: String(payload.message ?? payload.reason ?? '').trim() || null,
        timestamp: event.created_at,
        badge: 'error',
      });
    });

  return steps;
}
