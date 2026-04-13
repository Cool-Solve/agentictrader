import { Link, useSearchParams } from 'react-router';
import { useNews, useNewsSources } from '../api/hooks';
import StatusBadge from '../components/StatusBadge';

export default function NewsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const symbol = searchParams.get('symbol') || undefined;
  const newsQuery = useNews(symbol);
  const sourceQuery = useNewsSources();
  const { data, isLoading, error } = newsQuery;

  if (isLoading && sourceQuery.isLoading) return <Skeleton />;
  if (error) return <div className="text-danger text-sm">{error.message}</div>;
  if (!data) return null;

  const analyzed = data.filter((n) => n.status === 'analyzed');
  const processing = data.filter((n) => n.status === 'processing' || n.status === 'pending');
  const filtered = data.filter((n) => n.status === 'filtered' || n.status === 'error');

  return (
    <div>
      <div className="flex items-center gap-4 mb-4">
        <h2 className="text-lg font-semibold text-white">News</h2>
        <input
          type="text"
          placeholder="Filter by symbol..."
          className="bg-surface-lighter text-white text-sm rounded px-3 py-1.5 border border-border w-40"
          value={symbol ?? ''}
          onChange={(e) => {
            const val = e.target.value.trim().toUpperCase();
            setSearchParams(val ? { symbol: val } : {});
          }}
        />
      </div>

      {/* Stats bar */}
      <div className="flex gap-4 mb-4 text-xs text-muted">
        <span>Total: {data.length}</span>
        <span>Analyzed: {analyzed.length}</span>
        <span>Processing: {processing.length}</span>
        <span>Filtered: {filtered.length}</span>
      </div>

      <SourceMonitor
        sources={sourceQuery.data ?? []}
        isLoading={sourceQuery.isLoading}
        error={sourceQuery.error?.message ?? null}
      />

      {/* Sections */}
      {analyzed.length > 0 && (
        <Section title="Actionable" items={analyzed} />
      )}
      {processing.length > 0 && (
        <Section title="Processing" items={processing} />
      )}
      {filtered.length > 0 && (
        <Section title="Filtered" items={filtered} defaultCollapsed />
      )}
    </div>
  );
}

function SourceMonitor({
  sources,
  isLoading,
  error,
}: {
  sources: Array<{
    source: string;
    kind: string;
    status: string;
    stale: boolean;
    check_interval_seconds: number;
    last_checked_at: string | null;
    next_check_at: string | null;
    last_successful_ingest_at: string | null;
    headline_count: number;
    message: string | null;
  }>;
  isLoading: boolean;
  error: string | null;
}) {
  if (isLoading && sources.length === 0) {
    return (
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-5 gap-3 mb-6">
        {Array.from({ length: 5 }).map((_, index) => (
          <div key={index} className="bg-surface-light rounded-lg border border-border h-32 animate-pulse" />
        ))}
      </div>
    );
  }

  if (error && sources.length === 0) {
    return <div className="text-warning text-sm mb-6">Source monitor unavailable: {error}</div>;
  }

  if (sources.length === 0) return null;

  return (
    <div className="mb-6">
      <div className="flex items-center justify-between gap-3 mb-3">
        <div>
          <h3 className="text-sm font-semibold text-white">Source Monitor</h3>
          <p className="text-xs text-muted">Each card shows provider health, latest successful ingest, and the next scheduled check.</p>
        </div>
        {error ? <span className="text-xs text-warning">Refresh issue: {error}</span> : null}
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-5 gap-3">
        {sources.map((source) => (
          <SourceCard key={source.source} source={source} />
        ))}
      </div>
    </div>
  );
}

function SourceCard({
  source,
}: {
  source: {
    source: string;
    kind: string;
    status: string;
    stale: boolean;
    check_interval_seconds: number;
    last_checked_at: string | null;
    next_check_at: string | null;
    last_successful_ingest_at: string | null;
    headline_count: number;
    message: string | null;
  };
}) {
  const healthStatus = source.stale ? 'stale' : source.status;
  const messageClassName = healthStatus === 'ok' || healthStatus === 'disabled'
    ? 'text-muted'
    : healthStatus === 'error' || healthStatus === 'stopped'
      ? 'text-danger'
      : 'text-warning';

  return (
    <div className="bg-surface-light rounded-lg border border-border p-4">
      <div className="flex items-start justify-between gap-3 mb-3">
        <div>
          <p className="text-sm font-medium text-white">{formatSourceLabel(source.source)}</p>
          <p className="text-xs uppercase tracking-wide text-muted">{source.kind}</p>
        </div>
        <StatusBadge status={healthStatus} />
      </div>
      <div className="space-y-1 text-xs text-muted">
        <p>Next check: {formatNextCheck(source.next_check_at)}</p>
        <p>Schedule: every {formatInterval(source.check_interval_seconds)}</p>
        <p>Last checked: {formatDateTime(source.last_checked_at)}</p>
        <p>Last ingest: {formatDateTime(source.last_successful_ingest_at)}</p>
        <p>Headlines seen: {source.headline_count}</p>
      </div>
      {source.message ? <p className={`mt-3 text-xs ${messageClassName}`}>{source.message}</p> : null}
    </div>
  );
}

function Section({
  title,
  items,
  defaultCollapsed = false,
}: {
  title: string;
  items: Array<{
    headline: Record<string, unknown>;
    brief: Record<string, unknown> | null;
    analysis_runs: Array<{ stage: string; status: string; latency_ms: number | null }>;
    status: string;
    status_reason: string;
    matched_symbols: string[];
  }>;
  defaultCollapsed?: boolean;
}) {
  return (
    <details open={!defaultCollapsed} className="mb-4">
      <summary className="text-sm font-medium text-white cursor-pointer hover:text-accent-light mb-2">
        {title} ({items.length})
      </summary>
      <div className="space-y-2">
        {items.map((item, i) => (
          <NewsCard key={i} item={item} />
        ))}
      </div>
    </details>
  );
}

function NewsCard({
  item,
}: {
  item: {
    headline: Record<string, unknown>;
    brief: Record<string, unknown> | null;
    analysis_runs: Array<{ stage: string; status: string; latency_ms: number | null }>;
    status: string;
    status_reason: string;
    matched_symbols: string[];
  };
}) {
  const headline = item.headline;
  const title = String(headline.title ?? '');
  const source = String(headline.source ?? '');
  const headlineId = String(headline.id ?? '');
  const fetchedAt = headline.fetched_at ? new Date(String(headline.fetched_at)).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) : '';

  const finbert = item.analysis_runs.find((r) => r.stage === 'finbert_filter');
  const gemini = item.analysis_runs.find((r) => r.stage === 'gemini_deep_pass');

  return (
    <div className="bg-surface-light rounded-lg border border-border p-3">
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          <p className="text-sm text-white font-medium truncate">{title}</p>
          <div className="flex items-center gap-2 mt-1">
            <span className="text-xs text-muted">{source}</span>
            <span className="text-xs text-muted">{fetchedAt}</span>
            <StatusBadge status={item.status} />
          </div>
        </div>
      </div>

      {/* Pipeline Steps */}
      <div className="flex items-center gap-1 mt-2">
        <PipelineStep label="FinBERT" status={finbert?.status} latency={finbert?.latency_ms} />
        <span className="text-muted text-xs">-&gt;</span>
        <PipelineStep label="Gemini" status={gemini?.status} latency={gemini?.latency_ms} />
        <span className="text-muted text-xs">-&gt;</span>
        <PipelineStep label="Brief" status={item.brief ? 'ok' : undefined} />
      </div>

      {/* Brief details */}
      {item.brief && (
        <div className="mt-2 flex flex-wrap gap-2 text-xs">
          {Boolean(item.brief.direction) && <StatusBadge status={String(item.brief.direction)} />}
          {Boolean(item.brief.event_type) && (
            <span className="text-muted">{String(item.brief.event_type)}</span>
          )}
          {item.brief.magnitude != null && (
            <span className="text-muted">mag: {String(item.brief.magnitude)}</span>
          )}
          {item.matched_symbols.length > 0 && (
            <span className="text-accent-light">{item.matched_symbols.join(', ')}</span>
          )}
        </div>
      )}

      {headlineId ? (
        <div className="mt-3 pt-2 border-t border-border/50">
          <Link to={`/lineage?headline_id=${headlineId}`} className="text-xs text-accent-light hover:underline">
            View full flow
          </Link>
        </div>
      ) : null}
    </div>
  );
}

function PipelineStep({
  label,
  status,
  latency,
}: {
  label: string;
  status?: string;
  latency?: number | null;
}) {
  const dotColor = !status
    ? 'bg-surface-lighter'
    : status === 'accepted' || status === 'ok'
      ? 'bg-success'
      : status === 'rejected'
        ? 'bg-warning'
        : 'bg-danger';

  return (
    <div className="flex items-center gap-1">
      <div className={`w-2 h-2 rounded-full ${dotColor}`} />
      <span className="text-xs text-muted">{label}</span>
      {latency != null && <span className="text-xs text-muted opacity-60">{latency.toFixed(0)}ms</span>}
    </div>
  );
}

function Skeleton() {
  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">News</h2>
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-5 gap-3 mb-6">
        {Array.from({ length: 5 }).map((_, index) => (
          <div key={`source-${index}`} className="bg-surface-light rounded-lg border border-border h-32 animate-pulse" />
        ))}
      </div>
      <div className="space-y-2">
        {[1, 2, 3].map((i) => (
          <div key={i} className="bg-surface-light rounded-lg border border-border h-24 animate-pulse" />
        ))}
      </div>
    </div>
  );
}

function formatDateTime(value: string | null) {
  if (!value) return 'Never';
  return new Date(value).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' });
}

function formatInterval(seconds: number) {
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.round(seconds / 60);
  return `${minutes}m`;
}

function formatNextCheck(value: string | null) {
  if (!value) return 'Not scheduled';
  const target = new Date(value).getTime();
  const deltaSeconds = Math.round((target - Date.now()) / 1000);
  if (Math.abs(deltaSeconds) <= 5) return 'Due now';
  if (Math.abs(deltaSeconds) < 60) {
    return deltaSeconds > 0 ? `In ${deltaSeconds}s` : `${Math.abs(deltaSeconds)}s overdue`;
  }
  const deltaMinutes = Math.round(Math.abs(deltaSeconds) / 60);
  return deltaSeconds > 0 ? `In ${deltaMinutes}m` : `${deltaMinutes}m overdue`;
}

function formatSourceLabel(source: string) {
  const labels: Record<string, string> = {
    moneycontrol: 'Moneycontrol',
    livemint: 'LiveMint',
    economictimes: 'Economic Times',
    businessline: 'BusinessLine',
    marketaux: 'Marketaux',
  };
  return labels[source] ?? source;
}
