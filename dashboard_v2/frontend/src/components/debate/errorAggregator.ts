import type {
  DebateDetail,
  DebatePayloadView,
  LineageData,
  SystemEvent,
} from '../../types';
import { parseMessageSafe } from './format';

export type ErrorLayer = 'debate' | 'stage' | 'tool' | 'event' | 'risk';
export type ErrorSeverity = 'error' | 'warning';

export interface ErrorEntry {
  id: string;
  layer: ErrorLayer;
  severity: ErrorSeverity;
  title: string;
  message: string;
  detail?: Record<string, unknown> | string;
  sourceTab: 'overview' | 'trigger' | 'stages' | 'tools' | 'events' | 'execution';
  targetId?: string;
  occurredAt?: string | null;
}

const EXPECTED_STAGES = [
  'analyst_bull',
  'analyst_bear',
  'researcher',
  'risk_manager',
  'portfolio_manager',
] as const;

const STAGE_LABELS: Record<string, string> = {
  analyst_bull: 'Bull Analyst',
  analyst_bear: 'Bear Analyst',
  researcher: 'Researcher',
  risk_manager: 'Risk Manager',
  portfolio_manager: 'Portfolio Manager',
};

function coerceString(v: unknown): string | undefined {
  return typeof v === 'string' && v ? v : undefined;
}

function coerceNumber(v: unknown): number | undefined {
  return typeof v === 'number' && !Number.isNaN(v) ? v : undefined;
}

export function collectErrors(input: {
  detail: DebateDetail | undefined;
  timeline: SystemEvent[] | undefined;
  lineage: LineageData | undefined;
}): ErrorEntry[] {
  const out: ErrorEntry[] = [];
  const detail = input.detail;
  if (!detail) return out;
  const payload: DebatePayloadView = detail.payload ?? {};
  const toolCalls = Array.isArray(detail.tool_calls) ? detail.tool_calls : [];
  const transcript = Array.isArray(payload.transcript) ? payload.transcript : [];
  const payloadRec = payload as Record<string, unknown>;
  const status = coerceString(payload.status);

  // Debate-level
  const failureReason = coerceString(payload.failure_reason);
  if (failureReason) {
    out.push({
      id: 'debate:failure_reason',
      layer: 'debate',
      severity: 'error',
      title: `Debate ${status ?? 'failed'}`,
      message: failureReason,
      sourceTab: 'overview',
    });
  } else if (status && status !== 'completed' && status !== 'running') {
    out.push({
      id: 'debate:status',
      layer: 'debate',
      severity: status === 'cancelled' ? 'warning' : 'error',
      title: `Debate status: ${status}`,
      message:
        status === 'cancelled'
          ? 'Debate was cancelled before completing.'
          : 'Debate ended in a non-completed state.',
      sourceTab: 'overview',
    });
  }

  const memAttempts = coerceNumber(payloadRec.memory_sync_attempts);
  const memLastError = coerceString(payloadRec.memory_sync_last_error);
  if (memLastError && (memAttempts ?? 0) > 0) {
    out.push({
      id: 'debate:memory_sync',
      layer: 'debate',
      severity: 'warning',
      title: 'Memory sync error',
      message: memLastError,
      sourceTab: 'overview',
      detail: { attempts: memAttempts ?? 0 },
      occurredAt: coerceString(payloadRec.memory_sync_last_attempt_at),
    });
  }

  // Stage-level
  const turnsByNode = new Map(transcript.map((t) => [t.node, t]));
  const pmTurn = turnsByNode.get('portfolio_manager');
  const riskTurn = turnsByNode.get('risk_manager');

  if (pmTurn) {
    const p = parseMessageSafe<Record<string, unknown>>(pmTurn.message);
    if (!p.ok && pmTurn.message) {
      out.push({
        id: 'stage:portfolio_manager:parse',
        layer: 'stage',
        severity: 'warning',
        title: 'Portfolio Manager output unparseable',
        message: p.error,
        sourceTab: 'stages',
        targetId: 'portfolio_manager',
        occurredAt: pmTurn.timestamp,
        detail: { raw: p.raw.slice(0, 500) },
      });
    }
  }
  if (riskTurn) {
    const p = parseMessageSafe<Record<string, unknown>>(riskTurn.message);
    if (!p.ok && riskTurn.message) {
      out.push({
        id: 'stage:risk_manager:parse',
        layer: 'stage',
        severity: 'warning',
        title: 'Risk Manager output unparseable',
        message: p.error,
        sourceTab: 'stages',
        targetId: 'risk_manager',
        occurredAt: riskTurn.timestamp,
        detail: { raw: p.raw.slice(0, 500) },
      });
    }
  }

  if (status === 'failed' || status === 'cancelled') {
    for (const stage of EXPECTED_STAGES) {
      if (!turnsByNode.has(stage)) {
        out.push({
          id: `stage:${stage}:missing`,
          layer: 'stage',
          severity: 'error',
          title: `${STAGE_LABELS[stage]} did not run`,
          message: 'No transcript turn was recorded for this stage.',
          sourceTab: 'stages',
          targetId: stage,
        });
      }
    }
  }

  // Tool-level
  for (let i = 0; i < toolCalls.length; i += 1) {
    const tc = toolCalls[i] ?? {};
    const err = coerceString((tc as Record<string, unknown>).error);
    if (err) {
      out.push({
        id: `tool:${i}:${coerceString((tc as Record<string, unknown>).name) ?? 'unknown'}`,
        layer: 'tool',
        severity: 'error',
        title: `Tool error: ${coerceString((tc as Record<string, unknown>).name) ?? 'unknown'}`,
        message: err,
        sourceTab: 'tools',
        targetId: String(i),
        occurredAt:
          coerceString((tc as Record<string, unknown>).called_at) ??
          coerceString((tc as Record<string, unknown>).completed_at),
        detail: tc as Record<string, unknown>,
      });
    }
  }

  // Event-level
  const events = Array.isArray(input.timeline) ? input.timeline : [];
  for (const ev of events) {
    const level = (ev.level ?? '').toLowerCase();
    if (level !== 'error' && level !== 'warning') continue;
    const msg =
      coerceString((ev.payload as Record<string, unknown>)?.message) ??
      coerceString((ev.payload as Record<string, unknown>)?.reason) ??
      coerceString((ev.payload as Record<string, unknown>)?.error) ??
      ev.event_type;
    out.push({
      id: `event:${ev.id}`,
      layer: 'event',
      severity: level === 'error' ? 'error' : 'warning',
      title: ev.event_type,
      message: msg,
      sourceTab: 'events',
      targetId: ev.id,
      occurredAt: ev.created_at,
      detail: ev.payload,
    });
  }

  // Risk veto (from lineage)
  const veto = input.lineage?.flow?.execution?.veto ?? null;
  if (veto && typeof veto === 'object') {
    const v = veto as Record<string, unknown>;
    const reason =
      coerceString(v.reason) ??
      coerceString(v.message) ??
      (Array.isArray(v.reasons) ? v.reasons.join(' · ') : undefined) ??
      'Risk manager vetoed the debate decision.';
    out.push({
      id: 'risk:veto',
      layer: 'risk',
      severity: 'error',
      title: 'Risk veto',
      message: reason,
      sourceTab: 'execution',
      detail: v,
    });
  }

  return out;
}

export function errorCountsByLayer(errors: ErrorEntry[]): Record<ErrorLayer, number> {
  const base: Record<ErrorLayer, number> = { debate: 0, stage: 0, tool: 0, event: 0, risk: 0 };
  for (const e of errors) base[e.layer] += 1;
  return base;
}
