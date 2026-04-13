import { useOverview } from '../api/hooks';
import KpiCard from '../components/KpiCard';
import StatusBadge from '../components/StatusBadge';

export default function OverviewPage() {
  const { data, isLoading, error } = useOverview();

  if (isLoading) return <PageSkeleton title="Overview" />;
  if (error) return <PageError title="Overview" error={error} />;
  if (!data) return null;

  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">Overview</h2>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3 mb-6">
        {data.kpis.map((kpi) => (
          <KpiCard key={kpi.label} label={kpi.label} value={kpi.value} subtitle={kpi.subtitle} />
        ))}
      </div>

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
      <div className="grid grid-cols-3 gap-3">
        {[1, 2, 3].map((i) => (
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
