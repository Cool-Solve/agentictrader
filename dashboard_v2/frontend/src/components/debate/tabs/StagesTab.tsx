import { useMemo, useRef } from 'react';
import type { DebateDetail, DebateTurnView } from '../../../types';
import DebateStageCard from '../DebateStageCard';
import { JsonBlock } from '../primitives';
import { formatIST, parseMessageSafe } from '../format';

const STAGES = ['analyst_bull', 'analyst_bear', 'researcher', 'risk_manager', 'portfolio_manager'];
const STAGE_LABELS: Record<string, string> = {
  analyst_bull: 'Bull Analyst',
  analyst_bear: 'Bear Analyst',
  researcher: 'Researcher',
  risk_manager: 'Risk Manager',
  portfolio_manager: 'Portfolio Manager',
};
const STAGE_SHORT: Record<string, string> = {
  analyst_bull: 'Bull',
  analyst_bear: 'Bear',
  researcher: 'Research',
  risk_manager: 'Risk',
  portfolio_manager: 'PM',
};

type StageStatus = 'complete' | 'parse_error' | 'pending' | 'skipped';

function coerceString(v: unknown): string | undefined {
  return typeof v === 'string' && v ? v : undefined;
}

function statusClass(status: StageStatus): string {
  switch (status) {
    case 'complete':
      return 'bg-success border-success';
    case 'parse_error':
      return 'bg-warning border-warning';
    case 'skipped':
      return 'bg-danger/60 border-danger';
    default:
      return 'bg-transparent border-surface-lighter';
  }
}

function statusGlyph(status: StageStatus): string {
  switch (status) {
    case 'complete':
      return '✓';
    case 'parse_error':
      return '!';
    case 'skipped':
      return '×';
    default:
      return '';
  }
}

export default function StagesTab({ detail }: { detail: DebateDetail }) {
  const { payload } = detail;
  const transcript: DebateTurnView[] = useMemo(
    () => (Array.isArray(payload.transcript) ? payload.transcript : []),
    [payload.transcript],
  );
  const toolCalls = useMemo(
    () => (Array.isArray(detail.tool_calls) ? detail.tool_calls : []),
    [detail.tool_calls],
  );
  const status = coerceString(payload.status) ?? null;
  const runFailed = status === 'failed' || status === 'cancelled';

  const sectionRefs = useRef<Record<string, HTMLDivElement | null>>({});

  const stageStatuses = useMemo(() => {
    const m = new Map<string, StageStatus>();
    let sawMissing = false;
    for (const stage of STAGES) {
      const turn = transcript.find((t) => t.node === stage);
      if (!turn) {
        if (runFailed && !sawMissing) {
          m.set(stage, 'skipped');
          sawMissing = true;
        } else if (runFailed) {
          m.set(stage, 'skipped');
        } else {
          m.set(stage, 'pending');
        }
        continue;
      }
      if (stage === 'risk_manager' || stage === 'portfolio_manager') {
        const p = parseMessageSafe(turn.message);
        m.set(stage, p.ok ? 'complete' : 'parse_error');
      } else {
        m.set(stage, 'complete');
      }
    }
    return m;
  }, [transcript, runFailed]);

  const jumpTo = (stage: string) => {
    const el = sectionRefs.current[stage];
    if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
  };

  const stageTools = useMemo(() => {
    const m = new Map<string, Record<string, unknown>[]>();
    const seenNames = new Set<string>();
    for (const stage of STAGES) {
      const turn = transcript.find((t) => t.node === stage);
      const names = new Set(turn?.tool_names ?? []);
      const stageCalls = toolCalls.filter((tc) => {
        const n = coerceString((tc as Record<string, unknown>).name);
        if (!n || !names.has(n)) return false;
        if (seenNames.has(`${stage}:${n}`)) return false;
        return true;
      });
      stageCalls.forEach((tc) => {
        const n = coerceString((tc as Record<string, unknown>).name) ?? '';
        seenNames.add(`${stage}:${n}`);
      });
      m.set(stage, stageCalls);
    }
    return m;
  }, [transcript, toolCalls]);

  return (
    <div className="space-y-4">
      {/* Horizontal pipeline */}
      <div className="bg-surface-light rounded-lg border border-border p-4">
        <div className="flex items-center gap-2 overflow-x-auto">
          {STAGES.map((stage, idx) => {
            const s = stageStatuses.get(stage) ?? 'pending';
            const turn = transcript.find((t) => t.node === stage);
            return (
              <div key={stage} className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={() => jumpTo(stage)}
                  className="flex items-center gap-2 group"
                  title={turn?.model}
                >
                  <span
                    className={`flex items-center justify-center w-6 h-6 rounded-full border-2 text-[10px] font-bold text-white ${statusClass(
                      s,
                    )}`}
                  >
                    {statusGlyph(s)}
                  </span>
                  <span
                    className={`text-[11px] font-medium whitespace-nowrap ${
                      s === 'complete' || s === 'parse_error' ? 'text-white' : 'text-muted'
                    } group-hover:text-accent-light`}
                  >
                    {STAGE_SHORT[stage]}
                  </span>
                </button>
                {idx < STAGES.length - 1 && (
                  <span className="w-6 h-px bg-surface-lighter" aria-hidden />
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Stage detail sections */}
      {STAGES.map((stage) => {
        const turn = transcript.find((t) => t.node === stage);
        const s = stageStatuses.get(stage) ?? 'pending';
        const tools = stageTools.get(stage) ?? [];
        return (
          <div
            key={stage}
            ref={(el) => {
              sectionRefs.current[stage] = el;
            }}
            className="bg-surface-light rounded-lg border border-border p-4 scroll-mt-24"
          >
            <div className="flex flex-wrap items-center gap-2 mb-3">
              <span
                className={`flex items-center justify-center w-5 h-5 rounded-full border-2 text-[10px] font-bold text-white ${statusClass(
                  s,
                )}`}
              >
                {statusGlyph(s)}
              </span>
              <h3 className="text-sm font-medium text-white">{STAGE_LABELS[stage]}</h3>
              {turn?.model && (
                <span className="rounded bg-surface px-1.5 py-0.5 font-mono text-[10px] text-muted">
                  {turn.model}
                </span>
              )}
              {turn?.timestamp && (
                <span className="text-[11px] text-muted">{formatIST(turn.timestamp)}</span>
              )}
              {tools.length > 0 && (
                <span className="rounded bg-surface-lighter px-1.5 py-0.5 text-[10px] text-muted">
                  {tools.length} tool call{tools.length === 1 ? '' : 's'}
                </span>
              )}
              {s === 'parse_error' && (
                <span className="rounded bg-warning/15 text-warning px-1.5 py-0.5 text-[10px]">
                  parse error
                </span>
              )}
              {s === 'skipped' && (
                <span className="rounded bg-danger/15 text-danger px-1.5 py-0.5 text-[10px]">
                  did not run
                </span>
              )}
              {s === 'pending' && status === 'running' && (
                <span className="rounded bg-accent/15 text-accent-light px-1.5 py-0.5 text-[10px]">
                  pending
                </span>
              )}
            </div>

            {turn ? (
              <>
                <DebateStageCard stage={stage} turn={turn} payload={payload} />
                {tools.length > 0 && (
                  <div className="mt-3 border-t border-border pt-3">
                    <p className="text-[11px] uppercase tracking-[0.18em] text-muted mb-1.5">
                      Tools used
                    </p>
                    <div className="space-y-1.5">
                      {tools.map((tc, i) => {
                        const name = coerceString((tc as Record<string, unknown>).name) ?? 'unknown';
                        const duration = (tc as Record<string, unknown>).duration_ms;
                        const cacheHit = Boolean((tc as Record<string, unknown>).cache_hit);
                        const err = coerceString((tc as Record<string, unknown>).error);
                        return (
                          <details key={i} className="text-[11px]">
                            <summary className="cursor-pointer text-muted hover:text-white flex items-center gap-2">
                              <span className="font-mono text-accent-light">{name}</span>
                              {typeof duration === 'number' && (
                                <span>{duration.toFixed(0)}ms</span>
                              )}
                              {cacheHit && <span className="text-success">cached</span>}
                              {err && <span className="text-danger">error</span>}
                            </summary>
                            <JsonBlock value={tc} />
                          </details>
                        );
                      })}
                    </div>
                  </div>
                )}
              </>
            ) : (
              <p className="text-xs text-muted italic">
                {s === 'skipped'
                  ? 'Stage did not produce output — the debate ended before reaching it.'
                  : 'Pending'}
              </p>
            )}
          </div>
        );
      })}
    </div>
  );
}
