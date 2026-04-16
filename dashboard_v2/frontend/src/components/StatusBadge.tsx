const colorMap: Record<string, string> = {
  ok: 'bg-success/20 text-success',
  fresh: 'bg-success/20 text-success',
  degraded: 'bg-warning/20 text-warning',
  stale: 'bg-warning/20 text-warning',
  stopped: 'bg-danger/20 text-danger',
  disabled: 'bg-surface-lighter text-muted',
  error: 'bg-danger/20 text-danger',
  missing: 'bg-surface-lighter text-muted',
  // decision actions
  BUY: 'bg-success/20 text-success',
  SELL: 'bg-danger/20 text-danger',
  SHORT: 'bg-danger/20 text-danger',
  COVER: 'bg-success/20 text-success',
  HOLD: 'bg-surface-lighter text-muted',
  Hold: 'bg-surface-lighter text-muted',
  'No Trade': 'bg-surface-lighter text-muted',
  Monitor: 'bg-accent/20 text-accent-light',
  // news status
  analyzed: 'bg-success/20 text-success',
  pending: 'bg-surface-lighter text-muted',
  filtered: 'bg-surface-lighter text-muted',
  processing: 'bg-accent/20 text-accent-light',
  requested: 'bg-surface-lighter text-muted',
  triggered: 'bg-accent/20 text-accent-light',
  running: 'bg-accent/20 text-accent-light',
  completed: 'bg-success/20 text-success',
  accepted: 'bg-success/20 text-success',
  rejected: 'bg-warning/20 text-warning',
  // event levels
  info: 'bg-accent/20 text-accent-light',
  warning: 'bg-warning/20 text-warning',
  // directions
  bullish: 'bg-success/20 text-success',
  bearish: 'bg-danger/20 text-danger',
  mixed: 'bg-warning/20 text-warning',
  neutral: 'bg-surface-lighter text-muted',
  // execution status
  submitted: 'bg-accent/20 text-accent-light',
  queued: 'bg-warning/20 text-warning',
  rechecking: 'bg-accent/20 text-accent-light',
  retrying: 'bg-accent/20 text-accent-light',
  decision_ready: 'bg-accent/20 text-accent-light',
  monitoring: 'bg-accent/20 text-accent-light',
  active: 'bg-accent/20 text-accent-light',
  paused: 'bg-warning/20 text-warning',
  open: 'bg-success/20 text-success',
  closed: 'bg-surface-lighter text-muted',
  vetoed: 'bg-warning/20 text-warning',
  hold: 'bg-surface-lighter text-muted',
  debate_limit: 'bg-warning/20 text-warning',
};

export default function StatusBadge({
  status,
  label,
  tip,
  className,
}: {
  status: string;
  label?: string;
  tip?: string;
  className?: string;
}) {
  const color = colorMap[status] ?? 'bg-surface-lighter text-muted';
  const display = label ?? status;
  const titleTip = tip ?? (label && label !== status ? status : undefined);
  return (
    <span
      title={titleTip}
      className={`inline-block px-2 py-0.5 rounded text-xs font-medium ${color} ${className ?? ''}`.trim()}
    >
      {display}
    </span>
  );
}
