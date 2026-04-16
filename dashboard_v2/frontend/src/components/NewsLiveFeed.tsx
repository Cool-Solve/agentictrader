import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router';
import { useRealtimeStore, type NewsEventLog, type NewsEventStage } from '../stores/realtimeStore';
import LiveIndicator from './LiveIndicator';

const STAGE_LABEL: Record<NewsEventStage, string> = {
  ingest: 'Headline ingested',
  groq_gate: 'Gate',
  gemini_deep_pass: 'Deep pass',
  analysis: 'Analysis',
  brief: 'Brief ready',
  trigger: 'Trigger fired',
  debate: 'Debate update',
  execution: 'Execution',
};

const STAGE_DOT_CLASS: Record<NewsEventStage, string> = {
  ingest: 'bg-accent',
  groq_gate: 'bg-warning',
  gemini_deep_pass: 'bg-warning',
  analysis: 'bg-warning',
  brief: 'bg-success',
  trigger: 'bg-accent-light',
  debate: 'bg-accent-light',
  execution: 'bg-success',
};

const SOURCE_LABEL: Record<string, string> = {
  moneycontrol: 'Moneycontrol',
  livemint: 'LiveMint',
  economictimes: 'Economic Times',
  businessline: 'BusinessLine',
  marketaux: 'Marketaux',
};

function formatRelativeTime(now: number, received: number): string {
  const delta = Math.max(0, Math.floor((now - received) / 1000));
  if (delta < 2) return 'just now';
  if (delta < 60) return `${delta}s ago`;
  const minutes = Math.floor(delta / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ago`;
}

function FeedRow({ event, now }: { event: NewsEventLog; now: number }) {
  const dot = STAGE_DOT_CLASS[event.stage] ?? 'bg-muted';
  const stageLabel = STAGE_LABEL[event.stage] ?? event.stage;
  const sourceLabel = event.source ? (SOURCE_LABEL[event.source] ?? event.source) : null;
  const statusSuffix = event.status ? ` · ${event.status}` : '';
  const latencySuffix = event.latency_ms != null ? ` · ${Math.round(event.latency_ms)}ms` : '';
  const headlineId = event.headline_id ?? '';

  const body = (
    <>
      <div className={`w-2 h-2 rounded-full ${dot} mt-1.5 shrink-0`} />
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-2">
          <span className="text-xs font-medium text-white">{stageLabel}</span>
          {sourceLabel && (
            <span className="text-[10px] uppercase tracking-wide text-muted">{sourceLabel}</span>
          )}
          {event.symbol && (
            <span className="text-[10px] font-medium text-accent-light">{event.symbol}</span>
          )}
          <span className="text-[10px] text-muted ml-auto shrink-0">
            {formatRelativeTime(now, event.received_at)}
          </span>
        </div>
        <p className="text-xs text-muted truncate">
          {event.title ?? event.headline_id ?? '—'}
          <span className="text-muted/70">
            {statusSuffix}
            {latencySuffix}
          </span>
        </p>
      </div>
    </>
  );

  const className =
    'news-feed-row flex items-start gap-2 rounded-md border border-border/60 bg-surface-light/60 px-3 py-2';

  if (headlineId) {
    return (
      <Link to={`/lineage?headline_id=${headlineId}`} className={`${className} hover:bg-surface-lighter`}>
        {body}
      </Link>
    );
  }
  return <div className={className}>{body}</div>;
}

export default function NewsLiveFeed() {
  const newsEvents = useRealtimeStore((s) => s.newsEvents);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    const interval = window.setInterval(() => setNow(Date.now()), 2000);
    return () => window.clearInterval(interval);
  }, []);

  const visible = useMemo(() => newsEvents.slice(0, 12), [newsEvents]);

  const stageCounts = useMemo(() => {
    const counts: Partial<Record<NewsEventStage, number>> = {};
    for (const event of newsEvents) {
      counts[event.stage] = (counts[event.stage] ?? 0) + 1;
    }
    return counts;
  }, [newsEvents]);

  return (
    <div className="mb-4 rounded-lg border border-border bg-surface-light p-3">
      <div className="flex items-center justify-between gap-3 mb-2">
        <div className="flex items-center gap-3">
          <h3 className="text-sm font-semibold text-white">Live news flow</h3>
          <div className="flex items-center gap-2 text-[11px] text-muted">
            <span>Ingested: {stageCounts.ingest ?? 0}</span>
            <span>·</span>
            <span>Analysis: {(stageCounts.groq_gate ?? 0) + (stageCounts.gemini_deep_pass ?? 0) + (stageCounts.analysis ?? 0)}</span>
            <span>·</span>
            <span>Briefs: {stageCounts.brief ?? 0}</span>
            <span>·</span>
            <span>Triggers: {stageCounts.trigger ?? 0}</span>
            <span>·</span>
            <span>Executions: {stageCounts.execution ?? 0}</span>
          </div>
        </div>
        <LiveIndicator />
      </div>
      {visible.length === 0 ? (
        <p className="text-xs text-muted py-2">
          Waiting for live events. Headlines, gate decisions, briefs, and executions will stream in here as they happen.
        </p>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-2 max-h-64 overflow-y-auto">
          {visible.map((event) => (
            <FeedRow key={event.key} event={event} now={now} />
          ))}
        </div>
      )}
    </div>
  );
}
