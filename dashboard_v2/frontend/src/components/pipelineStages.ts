import type { AnalysisRun } from '../types';

export type StageState = 'pending' | 'in-flight' | 'done' | 'error' | 'skipped';

export interface Stage {
  key: string;
  label: string;
  state: StageState;
  detail?: string;
  href?: string;
  badge?: { status: string; tip?: string };
}

export interface PipelineInput {
  source?: string | null;
  analysis_runs: AnalysisRun[];
  brief: Record<string, unknown> | null;
  trigger: { symbol?: string | null; kind?: string | null; cluster_size?: number } | null;
  debate: {
    decision_label?: string | null;
    decision_action?: string | null;
    confidence?: number | null;
    debate_id?: string | null;
  } | null;
  execution: {
    status?: string | null;
    side?: string | null;
    quantity?: number | null;
  } | null;
}

export const STATE_DOT: Record<StageState, string> = {
  pending: 'bg-surface-lighter',
  'in-flight': 'bg-accent animate-pulse',
  done: 'bg-success',
  error: 'bg-danger',
  skipped: 'bg-surface-lighter opacity-50',
};

export const STATE_RING: Record<StageState, string> = {
  pending: 'border-border/40',
  'in-flight': 'border-accent/60',
  done: 'border-success/40',
  error: 'border-danger/50',
  skipped: 'border-border/30',
};

function formatDuration(ms: number | null | undefined): string | undefined {
  if (ms == null || !Number.isFinite(ms)) return undefined;
  if (ms < 1000) return `${Math.round(ms)}ms`;
  return `${(ms / 1000).toFixed(1)}s`;
}

function findAnalysisRun(runs: AnalysisRun[], stage: string | string[]): AnalysisRun | undefined {
  const stages = Array.isArray(stage) ? stage : [stage];
  for (const target of stages) {
    const hit = runs.find((r) => r.stage === target);
    if (hit) return hit;
  }
  return undefined;
}

function ingestStage(input: PipelineInput): Stage {
  return {
    key: 'ingest',
    label: 'Ingest',
    state: 'done',
    detail: typeof input.source === 'string' ? input.source : undefined,
  };
}

function gateLabel(run: AnalysisRun): string {
  if (run.stage === 'ollama_triage') return 'Ollama';
  if (run.stage === 'groq_gate') return 'Groq';
  return 'FinBERT';
}

function gateDetail(run: AnalysisRun, duration: string | undefined): string {
  const parts: string[] = [];
  if (run.stage === 'ollama_triage') {
    const out = run.output_payload ?? {};
    const relevance = typeof out.relevance === 'string' ? (out.relevance as string) : null;
    const sentiment = typeof out.sentiment === 'string' ? (out.sentiment as string) : null;
    if (relevance && relevance !== 'actionable') parts.push(relevance);
    if (sentiment && sentiment !== 'neutral') parts.push(sentiment);
  }
  if (duration) parts.push(duration);
  return parts.join(' · ') || undefined as unknown as string;
}

function gateStage(runs: AnalysisRun[]): Stage {
  const run = findAnalysisRun(runs, ['ollama_triage', 'groq_gate', 'finbert_filter']);
  if (!run) {
    return { key: 'gate', label: 'Gate', state: 'pending', detail: 'waiting' };
  }
  const label = gateLabel(run);
  const duration = formatDuration(run.latency_ms);
  if (run.status === 'accepted' || run.status === 'ok') {
    return { key: 'gate', label, state: 'done', detail: gateDetail(run, duration) };
  }
  if (run.status === 'rejected') {
    return {
      key: 'gate',
      label,
      state: 'skipped',
      detail: `rejected${duration ? ` · ${duration}` : ''}`,
    };
  }
  return { key: 'gate', label, state: 'error', detail: run.status };
}

function deepPassStage(runs: AnalysisRun[], gate: Stage): Stage {
  const run = findAnalysisRun(runs, 'gemini_deep_pass');
  if (!run) {
    if (gate.state === 'done') {
      return { key: 'deep', label: 'Deep pass', state: 'in-flight', detail: 'analyzing' };
    }
    if (gate.state === 'skipped' || gate.state === 'error') {
      return { key: 'deep', label: 'Deep pass', state: 'skipped' };
    }
    return { key: 'deep', label: 'Deep pass', state: 'pending' };
  }
  const duration = formatDuration(run.latency_ms);
  if (run.status === 'ok' || run.status === 'accepted') {
    return { key: 'deep', label: 'Deep pass', state: 'done', detail: duration };
  }
  if (run.status === 'error') {
    return { key: 'deep', label: 'Deep pass', state: 'error', detail: 'error' };
  }
  return { key: 'deep', label: 'Deep pass', state: 'done', detail: duration };
}

function briefStage(input: PipelineInput, deep: Stage): Stage {
  if (input.brief) {
    const direction =
      typeof input.brief.direction === 'string' ? (input.brief.direction as string) : undefined;
    const magnitude = input.brief.magnitude != null ? `mag ${String(input.brief.magnitude)}` : undefined;
    const detail = [direction, magnitude].filter(Boolean).join(' · ') || 'ready';
    return { key: 'brief', label: 'Brief', state: 'done', detail };
  }
  if (deep.state === 'done') {
    return { key: 'brief', label: 'Brief', state: 'in-flight', detail: 'building' };
  }
  if (deep.state === 'skipped' || deep.state === 'error') {
    return { key: 'brief', label: 'Brief', state: 'skipped' };
  }
  return { key: 'brief', label: 'Brief', state: 'pending' };
}

function triggerStage(input: PipelineInput, brief: Stage): Stage {
  if (input.trigger) {
    const clusterSize = input.trigger.cluster_size ?? 1;
    const symbolDetail = input.trigger.symbol
      ? `for ${input.trigger.symbol}`
      : input.trigger.kind ?? 'fired';
    const detail = clusterSize > 1 ? `${symbolDetail} · ${clusterSize} sources` : symbolDetail;
    return {
      key: 'trigger',
      label: 'Trigger',
      state: 'done',
      detail,
    };
  }
  if (brief.state === 'done') {
    const direction =
      typeof input.brief?.direction === 'string' ? (input.brief?.direction as string) : undefined;
    if (direction === 'neutral' || direction === 'mixed') {
      return { key: 'trigger', label: 'Trigger', state: 'skipped', detail: direction };
    }
    return { key: 'trigger', label: 'Trigger', state: 'in-flight', detail: 'evaluating' };
  }
  if (brief.state === 'skipped' || brief.state === 'error') {
    return { key: 'trigger', label: 'Trigger', state: 'skipped' };
  }
  return { key: 'trigger', label: 'Trigger', state: 'pending' };
}

function debateStage(input: PipelineInput, trigger: Stage): Stage {
  if (input.debate) {
    const state: StageState = input.debate.decision_label ? 'done' : 'in-flight';
    return {
      key: 'debate',
      label: 'Debate',
      state,
      detail: input.debate.decision_label
        ? `${input.debate.decision_label}${
            input.debate.confidence != null
              ? ` · ${Math.round(Number(input.debate.confidence) * 100)}%`
              : ''
          }`
        : 'in progress',
      href: input.debate.debate_id ? `/debates/${input.debate.debate_id}` : undefined,
      badge: input.debate.decision_label
        ? { status: input.debate.decision_label, tip: input.debate.decision_action ?? undefined }
        : undefined,
    };
  }
  if (trigger.state === 'done') {
    return { key: 'debate', label: 'Debate', state: 'in-flight', detail: 'starting' };
  }
  if (trigger.state === 'skipped') {
    return { key: 'debate', label: 'Debate', state: 'skipped' };
  }
  return { key: 'debate', label: 'Debate', state: 'pending' };
}

function executionStage(input: PipelineInput, debate: Stage): Stage {
  const exec = input.execution;
  if (exec && exec.status) {
    if (exec.status === 'executed') {
      const detail = [exec.side, exec.quantity != null ? `${exec.quantity}` : undefined]
        .filter(Boolean)
        .join(' ');
      return {
        key: 'execution',
        label: 'Execution',
        state: 'done',
        detail: detail || 'executed',
        badge: { status: 'executed' },
      };
    }
    if (exec.status === 'pending') {
      return { key: 'execution', label: 'Execution', state: 'in-flight', detail: 'placing order' };
    }
    if (exec.status === 'skipped') {
      return { key: 'execution', label: 'Execution', state: 'skipped', detail: 'no trade' };
    }
    if (exec.status === 'none') {
      // Distinguish "no execution yet" from a meaningful status; fall through to debate-driven defaults.
    } else {
      return { key: 'execution', label: 'Execution', state: 'done', detail: exec.status };
    }
  }
  if (debate.state === 'done') {
    return { key: 'execution', label: 'Execution', state: 'pending', detail: 'awaiting' };
  }
  if (debate.state === 'skipped') {
    return { key: 'execution', label: 'Execution', state: 'skipped' };
  }
  return { key: 'execution', label: 'Execution', state: 'pending' };
}

export function computePipelineStages(input: PipelineInput): Stage[] {
  const ingest = ingestStage(input);
  const gate = gateStage(input.analysis_runs);
  const deep = deepPassStage(input.analysis_runs, gate);
  const brief = briefStage(input, deep);
  const trigger = triggerStage(input, brief);
  const debate = debateStage(input, trigger);
  const execution = executionStage(input, debate);
  return [ingest, gate, deep, brief, trigger, debate, execution];
}

export function findActiveInFlightStage(stages: Stage[]): Stage | null {
  return stages.find((stage) => stage.state === 'in-flight') ?? null;
}
