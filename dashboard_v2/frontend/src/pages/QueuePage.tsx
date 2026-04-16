import { useState } from 'react';
import { Link } from 'react-router';
import { useQueue } from '../api/hooks';
import StatusBadge from '../components/StatusBadge';
import type { PendingQueueItem } from '../types';

function formatIst(value: string | null | undefined): string {
  if (!value) return '--';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return '--';
  return parsed.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' });
}

function timeAgo(value: string | null | undefined): string {
  if (!value) return '';
  const diff = Date.now() - new Date(value).getTime();
  if (diff < 0) return 'in ' + formatDuration(-diff);
  return formatDuration(diff) + ' ago';
}

function formatDuration(ms: number): string {
  const s = Math.floor(ms / 1000);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  return `${h}h ${m % 60}m`;
}

function ActionModeLabel({ mode }: { mode: string }) {
  const labels: Record<string, string> = {
    recheck_trigger: 'Recheck Trigger',
    retry_decision: 'Retry Decision',
  };
  return <span>{labels[mode] ?? mode}</span>;
}

function QueueRow({ item }: { item: PendingQueueItem }) {
  const isActive = !item.resolved_at;
  const lineageLink = item.headline_id
    ? `/lineage?headline_id=${item.headline_id}`
    : item.debate_id
      ? `/lineage?debate_id=${item.debate_id}`
      : null;

  return (
    <tr className={`border-t border-border/60 ${isActive ? '' : 'opacity-60'}`}>
      <td className="py-2 pr-3">
        <Link to={`/stock/${item.symbol}`} className="font-medium text-white hover:text-accent-light">
          {item.symbol}
        </Link>
      </td>
      <td className="py-2 pr-3">
        <StatusBadge status={item.status} />
      </td>
      <td className="py-2 pr-3 text-muted text-xs">
        <ActionModeLabel mode={item.action_mode} />
      </td>
      <td className="py-2 pr-3 text-muted text-xs">{item.trigger_kind ?? '--'}</td>
      <td className="py-2 pr-3 text-muted text-xs">{item.attempt_count}</td>
      <td className="py-2 pr-3 text-xs">
        {item.next_check_at ? (
          <span className="text-muted" title={formatIst(item.next_check_at)}>
            {timeAgo(item.next_check_at)}
          </span>
        ) : (
          <span className="text-muted">--</span>
        )}
      </td>
      <td className="py-2 pr-3 text-xs text-muted max-w-xs truncate" title={item.note ?? item.queue_reason ?? item.reason ?? undefined}>
        {item.note ?? item.queue_reason ?? item.reason ?? '--'}
      </td>
      <td className="py-2 pr-3 text-xs text-muted" title={formatIst(item.created_at)}>
        {timeAgo(item.created_at)}
      </td>
      <td className="py-2 text-xs">
        {lineageLink ? (
          <Link to={lineageLink} className="text-accent-light hover:underline">
            Lineage
          </Link>
        ) : (
          <span className="text-muted">--</span>
        )}
      </td>
    </tr>
  );
}

export default function QueuePage() {
  const [statusFilter, setStatusFilter] = useState<string>('');
  const [symbolFilter, setSymbolFilter] = useState<string>('');
  const { data, isLoading, error } = useQueue({
    status: statusFilter || null,
    symbol: symbolFilter || null,
  });

  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-1">Queue</h2>
      <p className="text-xs text-muted mb-4">
        Pending actions awaiting debate or execution — triggers queued due to market close, connectivity issues, or retries.
      </p>

      {/* Filters */}
      <div className="flex gap-3 mb-4">
        <input
          type="text"
          placeholder="Symbol..."
          value={symbolFilter}
          onChange={(e) => setSymbolFilter(e.target.value.toUpperCase())}
          className="rounded border border-border bg-surface px-2.5 py-1.5 text-xs text-white w-32"
        />
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded border border-border bg-surface px-2.5 py-1.5 text-xs text-white"
        >
          <option value="">All statuses</option>
          <option value="queued">Queued</option>
          <option value="rechecking">Rechecking</option>
          <option value="retrying">Retrying</option>
          <option value="filled">Filled</option>
          <option value="hold">Hold</option>
          <option value="vetoed">Vetoed</option>
          <option value="no_decision">No Decision</option>
          <option value="expired">Expired</option>
          <option value="cancelled">Cancelled</option>
          <option value="failed">Failed</option>
          <option value="debate_limit">Debate Limit</option>
        </select>
      </div>

      {isLoading && (
        <div className="bg-surface-light rounded-lg border border-border p-8 text-center text-muted text-sm">Loading...</div>
      )}
      {error && (
        <div className="bg-danger/10 border border-danger/30 rounded-lg p-4 text-danger text-sm">{error.message}</div>
      )}

      {data && (
        <>
          {/* Active / Unresolved */}
          <div className="bg-surface-light rounded-lg border border-border p-4 mb-4">
            <h3 className="text-sm font-medium text-white mb-0.5">
              Active ({data.unresolved_count})
            </h3>
            <p className="text-xs text-muted mb-3">Pending actions that have not yet resolved.</p>
            {data.unresolved.length === 0 ? (
              <p className="text-xs text-muted py-2">No active pending actions.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs uppercase text-muted">
                      <th className="py-1 pr-3">Symbol</th>
                      <th className="py-1 pr-3">Status</th>
                      <th className="py-1 pr-3">Mode</th>
                      <th className="py-1 pr-3">Trigger</th>
                      <th className="py-1 pr-3">Attempts</th>
                      <th className="py-1 pr-3">Next Check</th>
                      <th className="py-1 pr-3">Reason</th>
                      <th className="py-1 pr-3">Created</th>
                      <th className="py-1">Links</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.unresolved.map((item) => (
                      <QueueRow key={item.id} item={item} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {/* Recently resolved */}
          <div className="bg-surface-light rounded-lg border border-border p-4">
            <h3 className="text-sm font-medium text-white mb-0.5">
              Recently Resolved ({data.resolved_count})
            </h3>
            <p className="text-xs text-muted mb-3">Actions that completed, expired, or were cancelled.</p>
            {data.resolved.length === 0 ? (
              <p className="text-xs text-muted py-2">No recently resolved actions.</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-left text-xs uppercase text-muted">
                      <th className="py-1 pr-3">Symbol</th>
                      <th className="py-1 pr-3">Status</th>
                      <th className="py-1 pr-3">Mode</th>
                      <th className="py-1 pr-3">Trigger</th>
                      <th className="py-1 pr-3">Attempts</th>
                      <th className="py-1 pr-3">Next Check</th>
                      <th className="py-1 pr-3">Reason</th>
                      <th className="py-1 pr-3">Created</th>
                      <th className="py-1">Links</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.resolved.map((item) => (
                      <QueueRow key={item.id} item={item} />
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
