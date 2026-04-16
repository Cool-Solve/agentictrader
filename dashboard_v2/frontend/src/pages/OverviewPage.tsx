import { useOverview } from '../api/hooks';
import ManualDebatePanel from '../components/ManualDebatePanel';
import KpiCard from '../components/KpiCard';
import StatusBadge from '../components/StatusBadge';
import type { MarketSessionStatus, PendingAfterOpenItem } from '../types';

export default function OverviewPage() {
  const { data, isLoading, error } = useOverview();

  if (isLoading) return <PageSkeleton title="Overview" />;
  if (error) return <PageError title="Overview" error={error} />;
  if (!data) return null;

  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">Overview</h2>

      <MarketStatusCard status={data.market_session} />

      {data.pending_after_open.length > 0 && (
        <PendingAfterOpenPanel items={data.pending_after_open} />
      )}

      {/* KPI Cards */}
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-3 mb-6">
        {data.kpis.map((kpi) => (
          <KpiCard key={kpi.label} label={kpi.label} value={kpi.value} subtitle={kpi.subtitle} />
        ))}
      </div>

      <ManualDebatePanel />

      {/* Heartbeats */}
      <div className="bg-surface-light rounded-lg border border-border p-4 mb-6">
        <h3 className="text-sm font-medium text-white mb-1">Core Service Health</h3>
        <p className="text-xs text-muted mb-3">Detailed activity heartbeats stay on the Health page.</p>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          {data.heartbeats.map((hb) => (
            <div key={hb.service} className="flex items-center gap-2">
              <div
                className={`w-2 h-2 rounded-full ${
                  hb.status === 'missing' || hb.status === 'stopped'
                    ? 'bg-danger'
                    : hb.stale
                      ? 'bg-warning'
                      : hb.status === 'ok'
                        ? 'bg-success'
                        : 'bg-danger'
                }`}
              />
              <span className="text-sm text-muted">{hb.service}</span>
              <StatusBadge
                status={hb.status === 'missing' || hb.status === 'stopped' ? hb.status : hb.stale ? 'stale' : hb.status}
              />
            </div>
          ))}
        </div>
      </div>

      {/* Last news */}
      {data.last_news_at && (
        <p className="text-xs text-muted">
          Last news ingest: {new Date(data.last_news_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })}
        </p>
      )}
    </div>
  );
}

function PageSkeleton({ title }: { title: string }) {
  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">{title}</h2>
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-8 gap-3">
        {[1, 2, 3, 4, 5, 6, 7, 8].map((i) => (
          <div key={i} className="bg-surface-light rounded-lg border border-border p-4 h-20 animate-pulse" />
        ))}
      </div>
    </div>
  );
}

function PageError({ title, error }: { title: string; error: Error }) {
  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">{title}</h2>
      <div className="bg-danger/10 border border-danger/30 rounded-lg p-4 text-danger text-sm">
        {error.message}
      </div>
    </div>
  );
}

const MARKET_STATUS_LABELS: Record<MarketSessionStatus['status'], string> = {
  open: 'OPEN',
  pre_open: 'PRE-OPEN',
  post_close: 'POST-CLOSE',
  weekend: 'WEEKEND',
  holiday: 'HOLIDAY',
  unknown: 'UNKNOWN',
};

function marketStatusDotClass(status: MarketSessionStatus['status']): string {
  if (status === 'open') return 'bg-success';
  if (status === 'pre_open' || status === 'post_close') return 'bg-warning';
  if (status === 'weekend' || status === 'holiday') return 'bg-danger';
  return 'bg-muted';
}

function formatIst(value: string | null | undefined): string {
  if (!value) return '—';
  const parsed = new Date(value);
  if (Number.isNaN(parsed.getTime())) return '—';
  return parsed.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' });
}

function MarketStatusCard({ status }: { status: MarketSessionStatus }) {
  const label = MARKET_STATUS_LABELS[status.status] ?? status.status.toUpperCase();
  const dotClass = marketStatusDotClass(status.status);
  return (
    <div className="bg-surface-light rounded-lg border border-border p-4 mb-4">
      <div className="flex items-center justify-between gap-4 flex-wrap">
        <div className="flex items-center gap-3">
          <span className={`w-3 h-3 rounded-full ${dotClass}`} />
          <div>
            <div className="text-sm font-semibold text-white">Market · {label}</div>
            <div className="text-xs text-muted mt-0.5">
              {status.reason}
              {status.holiday_name && (
                <>
                  {' '}
                  <span className="text-white font-medium">({status.holiday_name})</span>
                </>
              )}
            </div>
          </div>
        </div>
        {status.status !== 'open' && (
          <div className="text-xs text-muted">
            Next open:{' '}
            <span className="text-white font-medium">{formatIst(status.next_regular_open)}</span>
          </div>
        )}
      </div>
    </div>
  );
}

function PendingAfterOpenPanel({ items }: { items: PendingAfterOpenItem[] }) {
  return (
    <div className="bg-surface-light rounded-lg border border-border p-4 mb-4">
      <h3 className="text-sm font-medium text-white mb-1">Queued for next open</h3>
      <p className="text-xs text-muted mb-3">
        These triggers arrived while the market was closed and will execute once NSE reopens.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs uppercase text-muted">
              <th className="py-1 pr-4">Symbol</th>
              <th className="py-1 pr-4">Trigger</th>
              <th className="py-1 pr-4">Reason</th>
              <th className="py-1 pr-4">Next check (IST)</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={item.id} className="border-t border-border/60">
                <td className="py-1.5 pr-4 font-medium text-white">{item.symbol}</td>
                <td className="py-1.5 pr-4 text-muted">{item.trigger_kind ?? '—'}</td>
                <td className="py-1.5 pr-4 text-muted">{item.note ?? item.reason ?? '—'}</td>
                <td className="py-1.5 pr-4 text-muted">{formatIst(item.next_check_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
