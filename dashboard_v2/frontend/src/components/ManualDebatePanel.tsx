import { useState } from 'react';
import { Link } from 'react-router';
import { useManualDebateRuns, useWatchlist } from '../api/hooks';
import { useTriggerDebate } from '../api/mutations';
import StatusBadge from './StatusBadge';
import ConfirmDialog from './ConfirmDialog';

export default function ManualDebatePanel() {
  const { data, isLoading, error } = useWatchlist();
  const { data: manualRuns, isLoading: isLoadingManualRuns } = useManualDebateRuns(8);
  const triggerDebate = useTriggerDebate();
  const [symbol, setSymbol] = useState('');
  const [confirmDebate, setConfirmDebate] = useState<string | null>(null);

  const watchlist = data ?? [];
  const normalizedSymbol = symbol.trim().toUpperCase();

  const requestTrigger = (value: string) => {
    const normalized = value.trim().toUpperCase();
    if (!normalized) {
      return;
    }
    setConfirmDebate(normalized);
  };

  const handleConfirm = () => {
    if (!confirmDebate) {
      return;
    }
    triggerDebate.mutate(confirmDebate);
    if (normalizedSymbol === confirmDebate) {
      setSymbol('');
    }
    setConfirmDebate(null);
  };

  return (
    <>
      <div className="bg-surface-light rounded-lg border border-border p-4 mb-6">
        <div className="flex flex-col gap-1">
          <h3 className="text-sm font-medium text-white">Force Debate</h3>
          <p className="text-xs text-muted">
            Queue a manual debate for any symbol, or trigger one directly from the watchlist. The orchestrator will
            pick it up on its next poll.
          </p>
        </div>

        <form
          className="mt-4 flex flex-col gap-2 sm:flex-row"
          onSubmit={(event) => {
            event.preventDefault();
            requestTrigger(symbol);
          }}
        >
          <input
            type="text"
            value={symbol}
            onChange={(event) => setSymbol(event.target.value.toUpperCase())}
            placeholder="Enter symbol, e.g. RELIANCE"
            autoComplete="off"
            spellCheck={false}
            className="flex-1 rounded border border-border bg-surface px-3 py-2 text-sm text-white"
          />
          <button
            type="submit"
            disabled={!normalizedSymbol || triggerDebate.isPending}
            className="rounded bg-warning/15 px-4 py-2 text-sm font-medium text-warning hover:bg-warning/25 disabled:opacity-40"
          >
            {triggerDebate.isPending && triggerDebate.variables === normalizedSymbol ? 'Triggering...' : 'Trigger Debate'}
          </button>
        </form>

        <div className="mt-2 flex flex-wrap items-center gap-3 text-xs">
          <span className="text-muted">Use the exact trading symbol. Manual triggers still count toward the daily cap.</span>
          {triggerDebate.data ? <span className="text-success">{triggerDebate.data.message}</span> : null}
          {triggerDebate.error ? <span className="text-danger">{triggerDebate.error.message}</span> : null}
        </div>

        <div className="mt-4 border-t border-border/70 pt-4">
          <div className="mb-2 flex items-center justify-between gap-3">
            <p className="text-xs font-medium uppercase tracking-wider text-muted">Watchlist Quick Trigger</p>
            {watchlist.length > 0 ? <span className="text-xs text-muted">{watchlist.length} symbols</span> : null}
          </div>

          {isLoading ? <p className="text-xs text-muted">Loading watchlist symbols...</p> : null}
          {error ? <p className="text-xs text-warning">Watchlist unavailable: {error.message}</p> : null}
          {!isLoading && !error && watchlist.length === 0 ? (
            <p className="text-xs text-muted">No watchlist symbols yet. You can still trigger any symbol manually.</p>
          ) : null}
          {!isLoading && !error && watchlist.length > 0 ? (
            <div className="flex max-h-36 flex-wrap gap-2 overflow-y-auto pr-1">
              {watchlist.map((row) => (
                <button
                  key={row.symbol}
                  type="button"
                  onClick={() => requestTrigger(row.symbol)}
                  disabled={triggerDebate.isPending}
                  className="rounded border border-border bg-surface px-3 py-1.5 text-xs font-medium text-white hover:border-warning/60 hover:text-warning disabled:opacity-40"
                >
                  {triggerDebate.isPending && triggerDebate.variables === row.symbol ? 'Triggering...' : row.symbol}
                </button>
              ))}
            </div>
          ) : null}
        </div>

        <div className="mt-4 border-t border-border/70 pt-4">
          <div className="mb-2 flex items-center justify-between gap-3">
            <p className="text-xs font-medium uppercase tracking-wider text-muted">Recent Manual Runs</p>
            {manualRuns?.length ? <span className="text-xs text-muted">{manualRuns.length} tracked</span> : null}
          </div>

          {isLoadingManualRuns ? <p className="text-xs text-muted">Loading recent manual debate requests...</p> : null}
          {!isLoadingManualRuns && !manualRuns?.length ? (
            <p className="text-xs text-muted">Your recent manual requests will show up here with live status and the take.</p>
          ) : null}
          {!!manualRuns?.length && (
            <div className="space-y-2">
              {manualRuns.map((run) => (
                <div key={run.request_id} className="rounded border border-border/60 bg-surface px-3 py-3">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-medium text-white">{run.symbol}</span>
                      <StatusBadge status={run.status} />
                      {run.decision_label || run.decision_action ? (
                        <StatusBadge status={run.decision_label ?? run.decision_action ?? '-'} />
                      ) : null}
                      {run.confidence != null ? (
                        <span className="text-xs text-muted">{(run.confidence * 100).toFixed(0)}% confidence</span>
                      ) : null}
                    </div>
                    <span className="text-xs text-muted">{formatTimestamp(run.updated_at)}</span>
                  </div>

                  <p className="mt-1 text-xs text-muted">
                    {run.note ?? run.reasoning ?? 'Waiting for more debate output.'}
                  </p>

                  <div className="mt-2 flex flex-wrap items-center gap-3 text-xs">
                    <span className="text-muted">Requested {formatTimestamp(run.requested_at)}</span>
                    {run.transcript_count > 0 ? (
                      <span className="text-muted">{run.transcript_count} turns captured</span>
                    ) : null}
                    {run.debate_id ? (
                      <Link to={`/debates/${run.debate_id}`} className="text-accent-light hover:underline">
                        Open Debate
                      </Link>
                    ) : null}
                    <Link to={`/timeline?symbol=${run.symbol}`} className="text-accent-light hover:underline">
                      Live Timeline
                    </Link>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <ConfirmDialog
        open={!!confirmDebate}
        title="Trigger Manual Debate"
        message={`This will start a debate for ${confirmDebate}, consuming one of your daily debate slots. Continue?`}
        confirmLabel={triggerDebate.isPending ? 'Triggering...' : 'Trigger Debate'}
        onConfirm={handleConfirm}
        onCancel={() => setConfirmDebate(null)}
      />
    </>
  );
}

function formatTimestamp(value: string) {
  return new Date(value).toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}
