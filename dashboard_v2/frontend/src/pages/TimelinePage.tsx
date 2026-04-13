import { useSearchParams } from 'react-router';
import { useTimeline } from '../api/hooks';
import StatusBadge from '../components/StatusBadge';

export default function TimelinePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const symbol = searchParams.get('symbol') || undefined;
  const eventType = searchParams.get('event_type') || undefined;
  const level = searchParams.get('level') || undefined;
  const debateId = searchParams.get('debate_id') || undefined;

  const { data, isLoading, error } = useTimeline({ symbol, event_type: eventType, level, debate_id: debateId });

  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">Timeline</h2>

      {/* Filters */}
      <div className="flex flex-wrap gap-2 mb-4">
        <input
          type="text"
          placeholder="Symbol..."
          className="bg-surface-lighter text-white text-sm rounded px-3 py-1.5 border border-border w-32"
          value={symbol ?? ''}
          onChange={(e) => {
            const val = e.target.value.trim().toUpperCase();
            const newParams: Record<string, string> = {};
            if (val) newParams.symbol = val;
            if (eventType) newParams.event_type = eventType;
            if (level) newParams.level = level;
            if (debateId) newParams.debate_id = debateId;
            setSearchParams(newParams);
          }}
        />
        <input
          type="text"
          placeholder="Debate ID..."
          className="bg-surface-lighter text-white text-sm rounded px-3 py-1.5 border border-border w-56"
          value={debateId ?? ''}
          onChange={(e) => {
            const val = e.target.value.trim();
            const newParams: Record<string, string> = {};
            if (symbol) newParams.symbol = symbol;
            if (eventType) newParams.event_type = eventType;
            if (level) newParams.level = level;
            if (val) newParams.debate_id = val;
            setSearchParams(newParams);
          }}
        />
        <select
          className="bg-surface-lighter text-white text-sm rounded px-3 py-1.5 border border-border"
          value={eventType ?? ''}
          onChange={(e) => {
            const val = e.target.value;
            const newParams: Record<string, string> = {};
            if (symbol) newParams.symbol = symbol;
            if (val) newParams.event_type = val;
            if (level) newParams.level = level;
            if (debateId) newParams.debate_id = debateId;
            setSearchParams(newParams);
          }}
        >
          <option value="">All events</option>
          {['trigger', 'debate_started', 'debate_completed', 'risk_veto', 'fill', 'exit', 'kill_switch', 'alert', 'error', 'fallback'].map((t) => (
            <option key={t} value={t}>{t}</option>
          ))}
        </select>
        <select
          className="bg-surface-lighter text-white text-sm rounded px-3 py-1.5 border border-border"
          value={level ?? ''}
          onChange={(e) => {
            const val = e.target.value;
            const newParams: Record<string, string> = {};
            if (symbol) newParams.symbol = symbol;
            if (eventType) newParams.event_type = eventType;
            if (val) newParams.level = val;
            if (debateId) newParams.debate_id = debateId;
            setSearchParams(newParams);
          }}
        >
          <option value="">All levels</option>
          <option value="info">info</option>
          <option value="warning">warning</option>
          <option value="error">error</option>
        </select>
      </div>

      {isLoading && <div className="space-y-2">{[1, 2, 3].map((i) => <div key={i} className="bg-surface-light h-12 rounded-lg animate-pulse" />)}</div>}
      {error && <div className="text-danger text-sm">{error.message}</div>}

      {data && (
        <div className="space-y-1">
          {data.length === 0 && <p className="text-muted text-sm">No events found.</p>}
          {data.map((event) => (
            <div key={event.id} className="flex items-center gap-3 bg-surface-light rounded border border-border/50 px-3 py-2 text-xs">
              <span className="text-muted w-16 shrink-0">
                {new Date(event.created_at).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata', hour: '2-digit', minute: '2-digit', second: '2-digit' })}
              </span>
              <StatusBadge status={event.level} />
              <span className="text-white font-medium w-32 shrink-0 truncate">{event.event_type}</span>
              <span className="text-muted w-24 shrink-0">{event.source}</span>
              {event.symbol && <span className="text-accent-light">{event.symbol}</span>}
              <span className="text-muted truncate flex-1">
                {event.payload?.message ? String(event.payload.message) : ''}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
