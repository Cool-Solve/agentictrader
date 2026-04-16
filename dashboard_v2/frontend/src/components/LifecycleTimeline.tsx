import type { LineageData } from '../types';
import StatusBadge from './StatusBadge';
import {
  buildTimelineSteps,
  type DebateSkipInfo,
  type StepStatus,
  type TimelineStepData,
} from './lifecycleSteps';

// eslint-disable-next-line react-refresh/only-export-components
export { deriveDebateSkipReason, lineageToPipelineInput, type DebateSkipInfo } from './lifecycleSteps';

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

function statusDotClass(status: StepStatus): string {
  switch (status) {
    case 'ok':
      return 'bg-success';
    case 'error':
      return 'bg-danger';
    case 'warning':
      return 'bg-warning';
    case 'info':
      return 'bg-accent';
    case 'muted':
    default:
      return 'bg-surface-lighter';
  }
}

function TimelineStep({ step, isLast }: { step: TimelineStepData; isLast: boolean }) {
  const hasDetails = Boolean(step.details);
  const dotClass = statusDotClass(step.status);

  return (
    <li className="relative flex gap-4 pb-5 last:pb-0">
      {!isLast && (
        <span aria-hidden className="absolute left-[7px] top-4 h-full w-px bg-border" />
      )}
      <span
        aria-hidden
        className={`relative z-10 mt-1.5 h-3.5 w-3.5 shrink-0 rounded-full ring-2 ring-surface-light ${dotClass}`}
      />
      <div className="flex-1 min-w-0">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <p className="text-sm font-medium text-white">{step.title}</p>
          {step.badge ? <StatusBadge status={step.badge} /> : null}
          {step.latencyMs != null ? (
            <span className="text-xs text-muted">{step.latencyMs.toFixed(0)}ms</span>
          ) : null}
          {step.timestamp ? (
            <span className="ml-auto text-xs text-muted">{formatTimestamp(step.timestamp)}</span>
          ) : null}
        </div>
        {step.subtitle ? (
          <p className="mt-0.5 text-xs text-muted break-words">{step.subtitle}</p>
        ) : null}
        {hasDetails ? (
          <details className="mt-2 group">
            <summary className="cursor-pointer text-xs text-accent-light hover:underline list-none">
              <span className="group-open:hidden">Show details</span>
              <span className="hidden group-open:inline">Hide details</span>
            </summary>
            <div className="mt-2 rounded border border-border/60 bg-surface p-3">
              {step.details}
            </div>
          </details>
        ) : null}
      </div>
    </li>
  );
}

export default function LifecycleTimeline({
  data,
  debateSkipReason,
}: {
  data: LineageData;
  debateSkipReason: DebateSkipInfo | null;
}) {
  const steps = buildTimelineSteps(data, debateSkipReason);

  if (steps.length === 0) {
    return (
      <div className="bg-surface-light rounded-lg border border-border p-4 text-sm text-muted">
        No lifecycle events recorded for this headline yet.
      </div>
    );
  }

  return (
    <div className="bg-surface-light rounded-lg border border-border p-4">
      <h3 className="text-sm font-medium text-white mb-4">Lifecycle timeline</h3>
      <ol className="relative">
        {steps.map((step, index) => (
          <TimelineStep key={step.key} step={step} isLast={index === steps.length - 1} />
        ))}
      </ol>
    </div>
  );
}
