import { useState } from 'react';
import { useHealth, useNewsBackfillGaps } from '../api/hooks';
import { useCreateUpstoxAuthorizeUrl, useExchangeUpstoxToken } from '../api/mutations';
import StatusBadge from '../components/StatusBadge';
import type { NewsBackfillGap, UpstoxAuthorizeResponse, UpstoxConnectionStatus } from '../types';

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

      {/* Upstox token refresh */}
      <UpstoxTokenPanel connection={data.upstox_connection} />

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

      {/* Downtime gaps: news-pipeline catch-up events after laptop sleep */}
      <NewsBackfillGapsCard />

      {/* Alerts */}
      <EventTable title="Alerts" events={data.alerts} />
      <EventTable title="Errors" events={data.errors} />
      <EventTable title="Fallbacks" events={data.fallbacks} />
    </div>
  );
}

function formatGapDuration(seconds: number | null): string {
  if (seconds == null || !Number.isFinite(seconds)) return '—';
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  if (seconds < 86400) return `${(seconds / 3600).toFixed(1)}h`;
  return `${(seconds / 86400).toFixed(1)}d`;
}

function NewsBackfillGapsCard() {
  const { data, isLoading, error } = useNewsBackfillGaps(7);
  const gaps: NewsBackfillGap[] = data?.gaps ?? [];

  return (
    <div className="mb-6">
      <h3 className="text-sm font-semibold text-white mb-2">
        Downtime catch-up (last 7 days)
      </h3>
      <p className="text-xs text-muted mb-3">
        Logged when a news source heartbeat fell behind — e.g. after laptop sleep. Marketaux and
        yFinance can backfill; RSS items beyond feed depth are permanently missed.
      </p>
      <div className="bg-surface-light rounded-lg border border-border overflow-hidden">
        {isLoading && (
          <div className="p-4 text-xs text-muted">Loading…</div>
        )}
        {error && (
          <div className="p-4 text-xs text-danger">{error.message}</div>
        )}
        {!isLoading && !error && gaps.length === 0 && (
          <div className="p-4 text-xs text-muted">No catch-up events in the last 7 days.</div>
        )}
        {!isLoading && !error && gaps.length > 0 && (
          <table className="w-full text-xs">
            <thead className="text-muted">
              <tr>
                <th className="text-left px-3 py-2">When (IST)</th>
                <th className="text-left px-3 py-2">Source</th>
                <th className="text-left px-3 py-2">Gap</th>
                <th className="text-left px-3 py-2">Backfilled</th>
                <th className="text-left px-3 py-2">Strategy</th>
              </tr>
            </thead>
            <tbody>
              {gaps.map((gap, index) => (
                <tr
                  key={`${gap.created_at}-${gap.source}-${index}`}
                  className="border-t border-border"
                >
                  <td className="px-3 py-2 text-white">
                    {new Date(gap.created_at).toLocaleString('en-IN', {
                      timeZone: 'Asia/Kolkata',
                    })}
                  </td>
                  <td className="px-3 py-2 text-white">{gap.source ?? '—'}</td>
                  <td className="px-3 py-2 text-white">{formatGapDuration(gap.gap_seconds)}</td>
                  <td className="px-3 py-2 text-white">
                    {gap.inserted == null ? '—' : gap.inserted}
                    {gap.error ? <span className="text-danger ml-2">({gap.error})</span> : null}
                  </td>
                  <td className="px-3 py-2 text-muted">{gap.strategy ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}

function UpstoxTokenPanel({ connection }: { connection: UpstoxConnectionStatus }) {
  const authorize = useCreateUpstoxAuthorizeUrl();
  const exchange = useExchangeUpstoxToken();
  const [authInfo, setAuthInfo] = useState<UpstoxAuthorizeResponse | null>(null);
  const [redirectUrl, setRedirectUrl] = useState('');
  const [copied, setCopied] = useState(false);

  const handleGenerate = () => {
    setCopied(false);
    exchange.reset();
    authorize.mutate(undefined, {
      onSuccess: (response) => setAuthInfo(response),
    });
  };

  const handleCopy = async () => {
    if (!authInfo) return;
    try {
      await navigator.clipboard.writeText(authInfo.authorize_url);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  const handleSubmit = (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const trimmed = redirectUrl.trim();
    if (!trimmed) return;
    exchange.mutate(
      trimmed.startsWith('http') ? { redirect_url: trimmed } : { code: trimmed },
      {
        onSuccess: () => {
          setRedirectUrl('');
          setAuthInfo(null);
        },
      },
    );
  };

  const statusLabel = connection.connected ? 'connected' : connection.stale ? 'stale' : connection.status || 'unknown';
  const authorizeError = authorize.error instanceof Error ? authorize.error.message : null;
  const exchangeError = exchange.error instanceof Error ? exchange.error.message : null;

  return (
    <div className="bg-surface-light rounded-lg border border-border p-4 mb-6">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-semibold text-white">Upstox token</h3>
        <StatusBadge status={statusLabel} />
      </div>
      <div className="text-xs text-muted mb-3 space-y-0.5">
        {connection.auth_source && <div>Auth source: {connection.auth_source}</div>}
        {connection.last_checked_at && (
          <div>
            Last checked: {new Date(connection.last_checked_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })}
          </div>
        )}
        {connection.message && <div className="text-warning">{connection.message}</div>}
      </div>

      <ol className="space-y-3 text-xs text-muted">
        <li>
          <div className="flex items-center gap-2 mb-2">
            <span className="text-white font-medium">1. Generate login link</span>
            <button
              type="button"
              onClick={handleGenerate}
              disabled={authorize.isPending}
              className="px-2 py-1 rounded bg-accent/20 text-accent-light hover:bg-accent/30 disabled:opacity-50"
            >
              {authorize.isPending ? 'Generating…' : authInfo ? 'Regenerate' : 'Generate'}
            </button>
          </div>
          {authorizeError && <p className="text-danger">{authorizeError}</p>}
          {authInfo && (
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <a
                  href={authInfo.authorize_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-accent-light hover:underline break-all"
                >
                  {authInfo.authorize_url}
                </a>
                <button
                  type="button"
                  onClick={handleCopy}
                  className="px-2 py-0.5 rounded bg-surface-lighter text-white hover:bg-surface-lighter/70 shrink-0"
                >
                  {copied ? 'Copied' : 'Copy'}
                </button>
              </div>
              <p>Token file: <code className="text-white">{authInfo.token_file_path}</code></p>
            </div>
          )}
        </li>
        <li>
          <p className="text-white font-medium mb-1">2. Complete the Upstox login in a new tab</p>
          <p>After login you will be redirected to a URL containing <code>?code=…</code>.</p>
        </li>
        <li>
          <p className="text-white font-medium mb-1">3. Paste the redirect URL (or just the code)</p>
          <form onSubmit={handleSubmit} className="flex gap-2">
            <input
              type="text"
              value={redirectUrl}
              onChange={(e) => setRedirectUrl(e.target.value)}
              placeholder="https://…/?code=…  or paste just the code"
              className="flex-1 px-2 py-1 rounded bg-surface border border-border text-white text-xs focus:outline-none focus:border-accent"
            />
            <button
              type="submit"
              disabled={exchange.isPending || !redirectUrl.trim()}
              className="px-3 py-1 rounded bg-accent text-white hover:bg-accent/80 disabled:opacity-50"
            >
              {exchange.isPending ? 'Exchanging…' : 'Save token'}
            </button>
          </form>
          {exchangeError && <p className="text-danger mt-2">{exchangeError}</p>}
          {exchange.data?.ok && (
            <div className="mt-2 text-success">
              {exchange.data.message}
              {exchange.data.verified_user_id && <> (user: {exchange.data.verified_user_id})</>}
            </div>
          )}
        </li>
      </ol>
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
