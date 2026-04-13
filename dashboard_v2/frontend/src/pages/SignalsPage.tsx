import { useEffect, useRef } from 'react';
import { useParams, useSearchParams } from 'react-router';
import { useSignals, useWatchlist } from '../api/hooks';
import { useRefreshSymbolSnapshot } from '../api/mutations';
import StatusBadge from '../components/StatusBadge';

export default function SignalsPage() {
  const { symbol: paramSymbol } = useParams<{ symbol: string }>();
  const [searchParams, setSearchParams] = useSearchParams();
  const querySymbol = searchParams.get('symbol');
  const activeSymbol = (paramSymbol || querySymbol || '').toUpperCase() || null;
  const autoRefreshAttempted = useRef<string | null>(null);

  const { data: watchlist } = useWatchlist();
  const { data, isLoading, error } = useSignals(activeSymbol ?? null);
  const refreshSnapshot = useRefreshSymbolSnapshot();
  const activeRow = watchlist?.find((row) => row.symbol === activeSymbol) ?? null;

  useEffect(() => {
    if (!activeSymbol) {
      autoRefreshAttempted.current = null;
      return;
    }
    if (!data || data.snapshots.length > 0 || refreshSnapshot.isPending) {
      return;
    }
    if (autoRefreshAttempted.current === activeSymbol) {
      return;
    }
    autoRefreshAttempted.current = activeSymbol;
    refreshSnapshot.mutate(activeSymbol);
  }, [activeSymbol, data, refreshSnapshot]);

  return (
    <div>
      <div className="flex flex-wrap items-center gap-4 mb-4">
        <div className="flex items-center gap-4">
          <h2 className="text-lg font-semibold text-white">Signals</h2>
          <select
            className="bg-surface-lighter text-white text-sm rounded px-3 py-1.5 border border-border"
            value={activeSymbol ?? ''}
            onChange={(e) => setSearchParams(e.target.value ? { symbol: e.target.value } : {})}
          >
            <option value="">Select symbol...</option>
            {watchlist?.map((row) => (
              <option key={row.symbol} value={row.symbol}>
                {row.symbol}
              </option>
            ))}
          </select>
        </div>
        {activeRow && (
          <div className="flex items-center gap-3 text-xs text-muted">
            <StatusBadge status={activeRow.freshness_state} />
            <button
              onClick={() => activeSymbol && refreshSnapshot.mutate(activeSymbol)}
              disabled={!activeSymbol || refreshSnapshot.isPending}
              className="px-3 py-1.5 text-xs bg-accent/20 text-accent-light hover:bg-accent/30 rounded font-medium disabled:opacity-40"
            >
              {refreshSnapshot.isPending
                ? 'Refreshing...'
                : activeRow.freshness_state === 'missing'
                  ? 'Run Live Snapshot'
                  : 'Refresh Live Snapshot'}
            </button>
          </div>
        )}
      </div>

      {!activeSymbol && (
        <p className="text-muted text-sm">Select a symbol to view its signals.</p>
      )}

      {isLoading && <div className="bg-surface-light rounded-lg border border-border h-40 animate-pulse" />}
      {error && <div className="text-danger text-sm">{error.message}</div>}
      {refreshSnapshot.isError && (
        <div className="text-danger text-sm mb-4">{refreshSnapshot.error.message}</div>
      )}

      {activeSymbol && data && data.snapshots.length === 0 && (
        <div className="bg-surface-light rounded-lg border border-border p-4">
          <p className="text-sm text-white">No live snapshot yet for {activeSymbol}.</p>
          <p className="text-xs text-muted mt-1">
            Load one now to make this symbol available for analysis.
          </p>
          <div className="mt-3 flex items-center gap-3">
            <button
              onClick={() => refreshSnapshot.mutate(activeSymbol)}
              disabled={refreshSnapshot.isPending}
              className="px-3 py-1.5 text-xs bg-accent/20 text-accent-light hover:bg-accent/30 rounded font-medium disabled:opacity-40"
            >
              {refreshSnapshot.isPending ? 'Loading Live Snapshot...' : 'Load Live Snapshot'}
            </button>
          </div>
        </div>
      )}

      {data && data.snapshots.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {/* Technical */}
          <SignalPanel title="Technical" data={data.snapshots[0].technical} />
          {/* Sentiment */}
          <SignalPanel title="Sentiment" data={data.snapshots[0].sentiment} />
          {/* Fundamentals */}
          <SignalPanel title="Fundamentals" data={data.snapshots[0].fundamentals} />
        </div>
      )}

      {data && data.snapshots.length > 1 && (
        <details className="mt-4">
          <summary className="text-sm text-muted cursor-pointer hover:text-white">
            Previous snapshot
          </summary>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mt-3 opacity-70">
            <SignalPanel title="Technical" data={data.snapshots[1].technical} />
            <SignalPanel title="Sentiment" data={data.snapshots[1].sentiment} />
            <SignalPanel title="Fundamentals" data={data.snapshots[1].fundamentals} />
          </div>
        </details>
      )}
    </div>
  );
}

function SignalPanel({ title, data }: { title: string; data: Record<string, unknown> | null }) {
  if (!data) {
    return (
      <div className="bg-surface-light rounded-lg border border-border p-4">
        <h3 className="text-sm font-medium text-white mb-2">{title}</h3>
        <p className="text-xs text-muted">No data</p>
      </div>
    );
  }

  return (
    <div className="bg-surface-light rounded-lg border border-border p-4">
      <h3 className="text-sm font-medium text-white mb-3">{title}</h3>
      <div className="space-y-1.5">
        {Object.entries(data).map(([key, val]) => (
          <div key={key} className="flex justify-between text-xs">
            <span className="text-muted">{key}</span>
            <span className="text-white font-mono">
              {typeof val === 'number' ? val.toFixed(4) : String(val ?? '-')}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}
