import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { useWatchlist } from '../api/hooks';
import {
  useAddSymbol,
  useRefreshSymbolSnapshot,
  useRefreshWatchlistScope,
  useRemoveSymbol,
  useTriggerDebate,
} from '../api/mutations';
import StatusBadge from '../components/StatusBadge';
import ConfirmDialog from '../components/ConfirmDialog';

export default function WatchlistPage() {
  const { data, isLoading, error } = useWatchlist();
  const addSymbol = useAddSymbol();
  const refreshSymbol = useRefreshSymbolSnapshot();
  const refreshMissing = useRefreshWatchlistScope();
  const removeSymbol = useRemoveSymbol();
  const triggerDebate = useTriggerDebate();

  const [showAddDialog, setShowAddDialog] = useState(false);
  const [newSymbol, setNewSymbol] = useState('');
  const [confirmDebate, setConfirmDebate] = useState<string | null>(null);
  const autoRefreshAttempted = useRef(false);
  const rows = data ?? [];
  const missingCount = rows.filter((row) => row.freshness_state === 'missing').length;
  const staleCount = rows.filter((row) => row.freshness_state === 'stale').length;

  useEffect(() => {
    if (autoRefreshAttempted.current || refreshMissing.isPending) {
      return;
    }
    if (!data || !data.some((row) => row.freshness_state !== 'fresh')) {
      return;
    }
    autoRefreshAttempted.current = true;
    refreshMissing.mutate('stale');
  }, [data, refreshMissing]);

  if (isLoading) return <Skeleton />;
  if (error) return <div className="text-danger text-sm">{error.message}</div>;
  if (!data) return null;

  const handleAddSymbol = () => {
    const sym = newSymbol.trim().toUpperCase();
    if (sym) {
      addSymbol.mutate(sym);
      setNewSymbol('');
      setShowAddDialog(false);
    }
  };

  return (
    <div>
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-lg font-semibold text-white">Watchlist</h2>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted">{data.length} symbols</span>
          <button
            onClick={() => refreshMissing.mutate('stale')}
            disabled={refreshMissing.isPending || (missingCount === 0 && staleCount === 0)}
            className="px-3 py-1.5 text-xs bg-surface-lighter text-white hover:bg-surface-lighter/80 rounded font-medium disabled:opacity-40"
          >
            {refreshMissing.isPending
              ? 'Refreshing...'
              : missingCount > 0 || staleCount > 0
                ? `Refresh Live (${missingCount + staleCount})`
                : 'Live Loaded'}
          </button>
          <button
            onClick={() => setShowAddDialog(true)}
            className="px-3 py-1.5 text-xs bg-accent/20 text-accent-light hover:bg-accent/30 rounded font-medium"
          >
            + Add Symbol
          </button>
        </div>
      </div>

      {(missingCount > 0 || staleCount > 0 || refreshMissing.data?.errors.length) && (
        <div className="mb-4 rounded-lg border border-border bg-surface-light px-4 py-3 text-xs text-muted">
          <div className="flex flex-wrap items-center gap-3">
            <span>
              Missing: {missingCount} | Stale: {staleCount}
            </span>
            {refreshMissing.isPending && <span>Pulling live snapshots for symbols that need refresh.</span>}
            {!refreshMissing.isPending && refreshMissing.data?.refreshed.length ? (
              <span>Updated {refreshMissing.data.refreshed.length} symbol snapshots.</span>
            ) : null}
            {refreshMissing.data?.errors.length ? (
              <span className="text-warning">
                {refreshMissing.data.errors.length} refresh error{refreshMissing.data.errors.length === 1 ? '' : 's'}.
              </span>
            ) : null}
          </div>
        </div>
      )}

      {/* Add Symbol Dialog */}
      {showAddDialog && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60">
          <div className="bg-surface-light border border-border rounded-lg p-6 max-w-sm w-full mx-4">
            <h3 className="text-base font-semibold text-white mb-3">Add Symbol</h3>
            <input
              type="text"
              placeholder="e.g. TATAMOTORS"
              className="w-full bg-surface text-white text-sm rounded px-3 py-2 border border-border mb-4"
              value={newSymbol}
              onChange={(e) => setNewSymbol(e.target.value.toUpperCase())}
              onKeyDown={(e) => e.key === 'Enter' && handleAddSymbol()}
              autoFocus
            />
            <div className="flex gap-2 justify-end">
              <button
                onClick={() => { setShowAddDialog(false); setNewSymbol(''); }}
                className="px-4 py-2 text-sm text-muted hover:text-white bg-surface-lighter rounded"
              >
                Cancel
              </button>
              <button
                onClick={handleAddSymbol}
                disabled={!newSymbol.trim() || addSymbol.isPending}
                className="px-4 py-2 text-sm bg-accent/20 text-accent-light hover:bg-accent/30 rounded font-medium disabled:opacity-40"
              >
                {addSymbol.isPending ? 'Adding...' : 'Add'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Confirm Debate Dialog */}
      <ConfirmDialog
        open={!!confirmDebate}
        title="Trigger Manual Debate"
        message={`This will start a debate for ${confirmDebate}, consuming one of your daily debate slots. Continue?`}
        confirmLabel={triggerDebate.isPending ? 'Triggering...' : 'Trigger Debate'}
        onConfirm={() => {
          if (confirmDebate) triggerDebate.mutate(confirmDebate);
          setConfirmDebate(null);
        }}
        onCancel={() => setConfirmDebate(null)}
      />

      <div className="bg-surface-light rounded-lg border border-border overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-border text-left text-xs text-muted uppercase tracking-wider">
                <th className="px-4 py-3">Symbol</th>
                <th className="px-4 py-3">Price</th>
                <th className="px-4 py-3">Technical</th>
                <th className="px-4 py-3">Sentiment</th>
                <th className="px-4 py-3">Sector</th>
                <th className="px-4 py-3">Position</th>
                <th className="px-4 py-3">Freshness</th>
                <th className="px-4 py-3">Actions</th>
              </tr>
            </thead>
            <tbody>
              {data.map((row) => (
                <tr key={row.symbol} className="border-b border-border/50 hover:bg-surface-lighter/30">
                  <td className="px-4 py-3 font-medium text-white">{row.symbol}</td>
                  <td className="px-4 py-3 font-mono">
                    {row.last_price != null ? `${row.last_price.toFixed(2)}` : '-'}
                  </td>
                  <td className="px-4 py-3">
                    {row.technical_score != null ? (
                      <ScoreBar value={row.technical_score} />
                    ) : (
                      <span className="text-muted">-</span>
                    )}
                  </td>
                  <td className="px-4 py-3">
                    {row.sentiment_score != null ? (
                      <ScoreBar value={row.sentiment_score} />
                    ) : (
                      <span className="text-muted">-</span>
                    )}
                  </td>
                  <td className="px-4 py-3 text-muted">{row.sector ?? '-'}</td>
                  <td className="px-4 py-3 font-mono">
                    {row.position_qty !== 0 ? row.position_qty : '-'}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={row.freshness_state} />
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap gap-1.5">
                      <button
                        onClick={() => refreshSymbol.mutate(row.symbol)}
                        disabled={refreshSymbol.isPending}
                        className="text-xs text-white/80 hover:text-white disabled:opacity-40"
                      >
                        {refreshSymbol.isPending && refreshSymbol.variables === row.symbol
                          ? 'Loading...'
                          : row.freshness_state === 'missing'
                            ? 'Load'
                            : 'Refresh'}
                      </button>
                      <Link to={`/signals/${row.symbol}`} className="text-accent-light hover:underline text-xs">
                        Signals
                      </Link>
                      <button
                        onClick={() => setConfirmDebate(row.symbol)}
                        className="text-xs text-warning hover:text-white"
                      >
                        Debate
                      </button>
                      <button
                        onClick={() => removeSymbol.mutate(row.symbol)}
                        className="text-xs text-danger/60 hover:text-danger"
                        title="Remove from watchlist"
                      >
                        x
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function ScoreBar({ value }: { value: number }) {
  const pct = Math.round(((value + 1) / 2) * 100);
  const color = value > 0.2 ? 'bg-success' : value < -0.2 ? 'bg-danger' : 'bg-warning';
  return (
    <div className="flex items-center gap-2">
      <div className="w-16 h-1.5 bg-surface-lighter rounded-full overflow-hidden">
        <div className={`h-full rounded-full ${color}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs font-mono">{value.toFixed(2)}</span>
    </div>
  );
}

function Skeleton() {
  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">Watchlist</h2>
      <div className="space-y-2">
        {[1, 2, 3, 4, 5].map((i) => (
          <div key={i} className="bg-surface-light rounded-lg border border-border h-12 animate-pulse" />
        ))}
      </div>
    </div>
  );
}
