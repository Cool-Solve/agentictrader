import { Link } from 'react-router';
import type { NewsItem } from '../types';
import StatusBadge from './StatusBadge';
import {
  computePipelineStages,
  STATE_DOT,
  STATE_RING,
  type PipelineInput,
  type Stage,
} from './pipelineStages';

function buildPipelineInput(item: NewsItem): PipelineInput {
  const source =
    typeof item.headline.source === 'string' ? (item.headline.source as string) : null;
  return {
    source,
    analysis_runs: item.analysis_runs ?? [],
    brief: item.brief ?? null,
    trigger: item.trigger
      ? { symbol: item.trigger.symbol, kind: item.trigger.kind, cluster_size: item.trigger.cluster_size }
      : null,
    debate: item.debate
      ? {
          decision_label: item.debate.decision_label,
          decision_action: item.debate.decision_action,
          confidence: item.debate.confidence,
          debate_id: item.debate.debate_id,
        }
      : null,
    execution: item.execution
      ? {
          status: item.execution.status,
          side: item.execution.side ?? null,
          quantity: item.execution.quantity ?? null,
        }
      : null,
  };
}

export default function NewsPipelineTrail({ item }: { item: NewsItem }) {
  const stages = computePipelineStages(buildPipelineInput(item));

  return (
    <div className="flex flex-wrap items-stretch gap-1.5">
      {stages.map((stage, idx) => (
        <div key={stage.key} className="flex items-stretch">
          <StageCell stage={stage} />
          {idx < stages.length - 1 && (
            <div className="flex items-center px-1 text-muted text-xs select-none">→</div>
          )}
        </div>
      ))}
    </div>
  );
}

export function StageCell({ stage }: { stage: Stage }) {
  const body = (
    <div
      className={`flex flex-col gap-1 rounded-md border px-2 py-1.5 min-w-[84px] ${STATE_RING[stage.state]} bg-surface/40`}
    >
      <div className="flex items-center gap-1.5">
        <div className={`w-2 h-2 rounded-full ${STATE_DOT[stage.state]}`} />
        <span className="text-[11px] font-medium text-white">{stage.label}</span>
      </div>
      {stage.badge ? (
        <StatusBadge status={stage.badge.status} tip={stage.badge.tip} />
      ) : stage.detail ? (
        <span className="text-[10px] text-muted leading-tight">{stage.detail}</span>
      ) : null}
    </div>
  );
  if (stage.href) {
    return (
      <Link to={stage.href} className="hover:brightness-125">
        {body}
      </Link>
    );
  }
  return body;
}
