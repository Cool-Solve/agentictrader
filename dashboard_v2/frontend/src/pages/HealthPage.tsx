import { useHealth } from '../api/hooks';
import StatusBadge from '../components/StatusBadge';

export default function HealthPage() {
  const { data, isLoading, error } = useHealth();

  if (isLoading) return <div className="animate-pulse bg-surface-light h-40 rounded-lg" />;
  if (error) return <div className="text-danger text-sm">{error.message}</div>;
  if (!data) return null;

  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">Health</h2>

      {/* Heartbeats */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3 mb-6">
        {data.heartbeats.map((hb) => (
          <div key={hb.service} className="bg-surface-light rounded-lg border border-border p-4">
            <div className="flex items-center justify-between mb-2">
              <span className="text-sm font-medium text-white">{hb.service}</span>
              <StatusBadge status={hb.stale ? 'stale' : hb.status} />
            </div>
            <p className="text-xs text-muted">
              Last seen: {new Date(hb.last_seen_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })}
            </p>
            <p className="text-xs text-muted">Fresh for: {hb.fresh_for_seconds}s</p>
          </div>
        ))}
      </div>

      {/* Last successful ops */}
      <div className="flex gap-4 mb-6 text-xs text-muted">
        <span>Last news ingest: {data.last_successful_news_ingest ?? 'never'}</span>
        <span>
          Last debate:{' '}
          {data.last_successful_debate
            ? `${data.last_successful_debate.debate_id.slice(0, 8)}... at ${data.last_successful_debate.created_at}`
            : 'never'}
        </span>
      </div>

      {/* Alerts */}
      <EventTable title="Alerts" events={data.alerts} />
      <EventTable title="Errors" events={data.errors} />
      <EventTable title="Fallbacks" events={data.fallbacks} />
    </div>
  );
}

function EventTable({
  title,
  events,
}: {
  title: string;
  events: Array<{
    id: string;
    created_at: string;
    source: string;
    event_type: string;
    level: string;
    symbol: string | null;
    payload: Record<string, unknown>;
  }>;
}) {
  if (events.length === 0) return null;

  return (
    <details className="mb-4">
      <summary className="text-sm font-medium text-white cursor-pointer hover:text-accent-light mb-2">
        {title} ({events.length})
      </summary>
      <div className="space-y-1">
        {events.map((e) => (
          <div key={e.id} className="flex items-center gap-3 bg-surface-light rounded border border-border/50 px-3 py-2 text-xs">
            <span className="text-muted w-20 shrink-0">
              {new Date(e.created_at).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata' })}
            </span>
            <StatusBadge status={e.level} />
            <span className="text-muted">{e.source}</span>
            {e.symbol && <span className="text-accent-light">{e.symbol}</span>}
            <span className="text-muted truncate">{e.payload?.message ? String(e.payload.message) : ''}</span>
          </div>
        ))}
      </div>
    </details>
  );
}
