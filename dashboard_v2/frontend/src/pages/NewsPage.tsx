import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useNews, useNewsSources } from '../api/hooks';
import NewsLiveFeed from '../components/NewsLiveFeed';
import NewsPipelineTrail from '../components/NewsPipelineTrail';
import StatusBadge from '../components/StatusBadge';
import { useRealtimeStore } from '../stores/realtimeStore';
import type { NewsItem } from '../types';

const PAGE_SIZE_OPTIONS = [
  { label: '50', value: '50' },
  { label: '100', value: '100' },
  { label: 'All', value: 'all' },
];
const STATUS_FILTER_OPTIONS = [
  { label: 'All statuses', value: '' },
  { label: 'Actionable', value: 'analyzed' },
  { label: 'Processing', value: 'processing' },
  { label: 'Filtered', value: 'filtered' },
];

export default function NewsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const symbol = searchParams.get('symbol') || undefined;
  const source = searchParams.get('source') || undefined;
  const status = searchParams.get('status') || undefined;
  const queryText = searchParams.get('q') || undefined;
  const pageSizeParam = searchParams.get('page_size') || '50';
  const showingAll = pageSizeParam === 'all';
  const pageSize = showingAll ? undefined : normalizePositiveInt(searchParams.get('page_size'), 50);
  const page = showingAll ? 1 : normalizePositiveInt(searchParams.get('page'), 1);
  const newsQuery = useNews({ symbol, source, status, queryText, page, pageSize, allItems: showingAll });
  const sourceQuery = useNewsSources({ symbol, source, status, queryText, page, pageSize, allItems: showingAll });
  // Unfiltered source list for the dropdown — always shows all sources regardless of current filters
  const allSourcesQuery = useNewsSources({});
  const { data: pageData, isLoading, error } = newsQuery;
  const hasAdvancedFilters = Boolean(symbol || source || status || queryText);

  const sourceFilterOptions = useMemo(() => {
    const allOption = { label: 'All sources', value: '' };
    const sources = allSourcesQuery.data;
    if (!sources || sources.length === 0) return [allOption];
    return [
      allOption,
      ...sources.map((s) => ({ label: formatSourceLabel(s.source), value: s.source })),
    ];
  }, [allSourcesQuery.data]);

  if (!pageData && isLoading && sourceQuery.isLoading) return <Skeleton />;
  if (error) return <div className="text-danger text-sm">{error.message}</div>;
  if (!pageData) return null;

  const data = pageData.items;

  const analyzed = data.filter((n) => n.status === 'analyzed');
  const processing = data.filter((n) => n.status === 'processing' || n.status === 'pending');
  const filtered = data.filter((n) => n.status === 'filtered' || n.status === 'error');
  const onlyFiltered = filtered.length > 0 && analyzed.length === 0 && processing.length === 0;
  const executed = data.filter((n) => n.execution?.status === 'executed');
  const debated = data.filter((n) => n.debate != null);

  return (
    <div>
      <div className="flex flex-wrap items-center gap-3 mb-4">
        <h2 className="text-lg font-semibold text-white">News</h2>
        <span className="text-xs text-muted">Live flow · watch headlines progress from source to execution</span>
        <input
          type="text"
          placeholder="Search headlines..."
          className="bg-surface-lighter text-white text-sm rounded px-3 py-1.5 border border-border w-56"
          value={queryText ?? ''}
          onChange={(e) => {
            const val = e.target.value.trim();
            const next = new URLSearchParams(searchParams);
            setOrDeleteParam(next, 'q', val || null);
            next.set('page', '1');
            setSearchParams(next, { replace: true });
          }}
        />
        <input
          type="text"
          placeholder="Symbol..."
          className="bg-surface-lighter text-white text-sm rounded px-3 py-1.5 border border-border w-40"
          value={symbol ?? ''}
          onChange={(e) => {
            const val = e.target.value.trim().toUpperCase();
            const next = new URLSearchParams(searchParams);
            setOrDeleteParam(next, 'symbol', val || null);
            next.set('page', '1');
            setSearchParams(next, { replace: true });
          }}
        />
        <select
          className="bg-surface-lighter text-white text-sm rounded px-3 py-1.5 border border-border"
          value={source ?? ''}
          onChange={(e) => {
            const next = new URLSearchParams(searchParams);
            setOrDeleteParam(next, 'source', e.target.value || null);
            next.set('page', '1');
            setSearchParams(next, { replace: true });
          }}
        >
          {sourceFilterOptions.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <select
          className="bg-surface-lighter text-white text-sm rounded px-3 py-1.5 border border-border"
          value={status ?? ''}
          onChange={(e) => {
            const next = new URLSearchParams(searchParams);
            setOrDeleteParam(next, 'status', e.target.value || null);
            next.set('page', '1');
            setSearchParams(next, { replace: true });
          }}
        >
          {STATUS_FILTER_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <label className="flex items-center gap-2 text-xs text-muted">
          <span>Show</span>
          <select
            className="bg-surface-lighter text-white text-sm rounded px-3 py-1.5 border border-border"
            value={pageSizeParam}
            onChange={(e) => {
              const next = new URLSearchParams(searchParams);
              const nextValue = e.target.value;
              setOrDeleteParam(next, 'page_size', nextValue === '50' ? null : nextValue);
              next.set('page', '1');
              setSearchParams(next, { replace: true });
            }}
          >
            {PAGE_SIZE_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        {hasAdvancedFilters && (
          <button
            type="button"
            className="rounded border border-border bg-surface-light px-3 py-2 text-sm text-white hover:bg-surface-lighter"
            onClick={() => {
              const next = new URLSearchParams(searchParams);
              ['symbol', 'source', 'status', 'q', 'page'].forEach((key) => next.delete(key));
              setSearchParams(next, { replace: true });
            }}
          >
            Reset filters
          </button>
        )}
      </div>

      <NewsLiveFeed />

      {/* Stats bar */}
      <div className="flex flex-wrap gap-4 mb-4 text-xs text-muted">
        <span>Showing: {data.length}</span>
        <span>Total: {pageData.total_count}</span>
        <span>Analyzed: {analyzed.length}</span>
        <span>Processing: {processing.length}</span>
        <span>Filtered: {filtered.length}</span>
        <span>Debated: {debated.length}</span>
        <span>Executed: {executed.length}</span>
        {!pageData.showing_all && <span>Page: {pageData.page} / {pageData.total_pages}</span>}
      </div>

      <SourceMonitor
        sources={sourceQuery.data ?? []}
        isLoading={sourceQuery.isLoading}
        error={sourceQuery.error?.message ?? null}
      />

      {data.length === 0 && (
        <div className="mb-4 rounded-lg border border-border bg-surface-light p-4 text-sm text-muted">
          No recent headlines have been ingested yet.
        </div>
      )}

      {onlyFiltered && (
        <div className="mb-4 rounded-lg border border-warning/30 bg-warning/10 p-4 text-sm text-warning">
          Recent headlines are reaching the dashboard, but the latest items were filtered out because they did not
          match a tracked ticker closely enough to pass the news gate.
        </div>
      )}

      {/* Sections */}
      {processing.length > 0 && (
        <Section title="In-Flight" items={processing} />
      )}
      {analyzed.length > 0 && (
        <Section title="Actionable" items={analyzed} />
      )}
      {filtered.length > 0 && (
        <Section title="Filtered" items={filtered} defaultCollapsed={!onlyFiltered} />
      )}

      <PaginationBar
        page={pageData.page}
        totalPages={pageData.total_pages}
        hasPrev={pageData.has_prev}
        hasNext={pageData.has_next}
        showingAll={pageData.showing_all}
        totalCount={pageData.total_count}
        onPageChange={(nextPage) => {
          const next = new URLSearchParams(searchParams);
          setOrDeleteParam(next, 'page', nextPage <= 1 ? null : String(nextPage));
          setSearchParams(next);
        }}
      />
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
    filtered_count: number;
    actioned_count: number;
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
          <p className="text-xs text-muted">Each card shows provider health plus counts for the current filtered results view.</p>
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
    filtered_count: number;
    actioned_count: number;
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
        <p>Showing: {source.headline_count}</p>
        <p>Filtered: {source.filtered_count}</p>
        <p>Actioned: {source.actioned_count}</p>
      </div>
      {source.message ? <p className={`mt-3 text-xs ${messageClassName}`}>{source.message}</p> : null}
    </div>
  );
}

function PaginationBar({
  page,
  totalPages,
  hasPrev,
  hasNext,
  showingAll,
  totalCount,
  onPageChange,
}: {
  page: number;
  totalPages: number;
  hasPrev: boolean;
  hasNext: boolean;
  showingAll: boolean;
  totalCount: number;
  onPageChange: (page: number) => void;
}) {
  if (showingAll) {
    return <div className="mt-6 text-xs text-muted">Showing all {totalCount} headlines.</div>;
  }

  if (totalPages <= 1) return null;

  return (
    <div className="mt-6 flex items-center justify-between gap-3">
      <button
        type="button"
        className="rounded border border-border bg-surface-light px-3 py-2 text-sm text-white disabled:cursor-not-allowed disabled:opacity-50"
        onClick={() => onPageChange(page - 1)}
        disabled={!hasPrev}
      >
        Previous
      </button>
      <span className="text-xs text-muted">Page {page} of {totalPages}</span>
      <button
        type="button"
        className="rounded border border-border bg-surface-light px-3 py-2 text-sm text-white disabled:cursor-not-allowed disabled:opacity-50"
        onClick={() => onPageChange(page + 1)}
        disabled={!hasNext}
      >
        Next
      </button>
    </div>
  );
}

function normalizePositiveInt(value: string | null, fallback: number) {
  if (!value) return fallback;
  const parsed = Number.parseInt(value, 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : fallback;
}

function setOrDeleteParam(params: URLSearchParams, key: string, value: string | null) {
  if (value) {
    params.set(key, value);
    return;
  }
  params.delete(key);
}

function Section({
  title,
  items,
  defaultCollapsed = false,
}: {
  title: string;
  items: NewsItem[];
  defaultCollapsed?: boolean;
}) {
  return (
    <details open={!defaultCollapsed} className="mb-4">
      <summary className="text-sm font-medium text-white cursor-pointer hover:text-accent-light mb-2">
        {title} ({items.length})
      </summary>
      <div className="space-y-2">
        {items.map((item, i) => (
          <NewsCard key={String((item.headline as { id?: string }).id ?? i)} item={item} />
        ))}
      </div>
    </details>
  );
}

function useRecentHeadlineIds(windowMs = 90_000): Set<string> {
  const newsEvents = useRealtimeStore((s) => s.newsEvents);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const interval = window.setInterval(() => setNow(Date.now()), 5000);
    return () => window.clearInterval(interval);
  }, []);
  return useMemo(() => {
    const ids = new Set<string>();
    for (const event of newsEvents) {
      if (event.event_type !== 'news_raw') continue;
      if (!event.headline_id) continue;
      if (now - event.received_at <= windowMs) ids.add(event.headline_id);
    }
    return ids;
  }, [newsEvents, now, windowMs]);
}

function NewsCard({ item }: { item: NewsItem }) {
  const recentIds = useRecentHeadlineIds();
  const headline = item.headline;
  const title = String(headline.title ?? '');
  const source = String(headline.source ?? '');
  const headlineId = String(headline.id ?? '');
  const fetchedAtRaw = headline.fetched_at ? String(headline.fetched_at) : '';
  const fetchedAtDate = fetchedAtRaw ? new Date(fetchedAtRaw) : null;
  const fetchedAt = fetchedAtDate
    ? fetchedAtDate.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })
    : '';

  const justArrived =
    (headlineId && recentIds.has(headlineId)) ||
    (fetchedAtDate ? Date.now() - fetchedAtDate.getTime() < 90_000 : false);

  const rootClass = [
    'bg-surface-light rounded-lg border border-border p-3 transition-shadow',
    justArrived ? 'news-card-arrived ring-1 ring-accent/40' : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <div className={rootClass}>
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          <p className="text-sm text-white font-medium truncate">{title}</p>
          <div className="flex items-center gap-2 mt-1 flex-wrap">
            <span className="text-xs text-muted">{source}</span>
            <span className="text-xs text-muted">{fetchedAt}</span>
            <StatusBadge status={item.status} />
            {justArrived && (
              <span className="text-[10px] uppercase tracking-wide text-accent-light">just arrived</span>
            )}
          </div>
        </div>
      </div>

      <div className="mt-3">
        <NewsPipelineTrail item={item} />
      </div>

      {item.status_reason ? (
        <p className="mt-2 text-xs text-muted">{item.status_reason}</p>
      ) : null}

      {(item.brief || item.matched_symbols.length > 0) && (
        <div className="mt-2 flex flex-wrap gap-2 text-xs">
          {item.brief && Boolean(item.brief.direction) && (
            <StatusBadge status={String(item.brief.direction)} />
          )}
          {item.brief && Boolean(item.brief.event_type) && (
            <span className="text-muted">{String(item.brief.event_type)}</span>
          )}
          {item.brief && item.brief.magnitude != null && (
            <span className="text-muted">mag: {String(item.brief.magnitude)}</span>
          )}
          {item.matched_symbols.length > 0 && (
            <span className="text-accent-light">{item.matched_symbols.join(', ')}</span>
          )}
        </div>
      )}

      {(item.debate || item.execution) && (
        <div className="mt-3 flex flex-wrap items-center gap-3 text-xs">
          {item.debate && (
            <Link to={`/debates/${item.debate.debate_id}`} className="text-accent-light hover:underline">
              Debate → {item.debate.decision_label ?? 'in progress'}
              {item.debate.confidence != null
                ? ` (${Math.round(Number(item.debate.confidence) * 100)}%)`
                : ''}
            </Link>
          )}
          {item.execution?.status === 'executed' && (
            <span className="text-success">
              Trade executed {item.execution.side ? `· ${item.execution.side}` : ''}{' '}
              {item.execution.quantity != null ? `× ${item.execution.quantity}` : ''}
              {item.execution.price != null ? ` @ ${item.execution.price}` : ''}
            </span>
          )}
          {item.execution?.status === 'pending' && (
            <span className="text-accent-light">Trade pending…</span>
          )}
          {item.execution?.status === 'skipped' && (
            <span className="text-muted">No trade (hold / no-trade)</span>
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
  if (labels[source]) return labels[source];
  // Turn GOOGLENEWS_TICKER → Google News Ticker, rss_custom → Rss Custom, etc.
  return source
    .toLowerCase()
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}
