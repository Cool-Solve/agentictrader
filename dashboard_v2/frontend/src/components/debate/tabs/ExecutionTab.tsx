import type { DebateDetail, LineageData, SystemEvent, TradeDecisionView } from '../../../types';
import StatusBadge from '../../StatusBadge';
import { JsonBlock } from '../primitives';
import { formatIST } from '../format';

function coerceString(v: unknown): string | undefined {
  return typeof v === 'string' && v ? v : undefined;
}

function coerceNumber(v: unknown): number | null {
  return typeof v === 'number' && !Number.isNaN(v) ? v : null;
}

function Money({ value }: { value: number | null | undefined }) {
  if (value == null) return <span className="text-muted">-</span>;
  return (
    <span className="font-mono text-white">
      ₹{value.toLocaleString('en-IN', { maximumFractionDigits: 2 })}
    </span>
  );
}

function Metric({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div>
      <p className="text-[11px] uppercase tracking-[0.18em] text-muted">{label}</p>
      <p className="text-sm text-white font-mono">{value}</p>
    </div>
  );
}

export default function ExecutionTab({
  detail,
  lineage,
  isLoading,
  timeline,
}: {
  detail: DebateDetail;
  lineage: LineageData | undefined;
  isLoading: boolean;
  timeline: SystemEvent[] | undefined;
}) {
  const decision = (detail.payload.decision ?? {}) as Partial<TradeDecisionView>;
  const flow = lineage?.flow;
  const execution = flow?.execution;
  const veto = execution?.veto ?? null;

  const pendingActions = (timeline ?? []).filter((e) => e.event_type === 'pending_action');
  const monitorPlans = (timeline ?? []).filter((e) => e.event_type === 'monitor_plan');

  if (isLoading && !lineage) {
    return <div className="animate-pulse bg-surface-light h-60 rounded-lg" />;
  }

  const trades = Array.isArray(lineage?.trades) ? lineage!.trades : [];

  const plannedEntry = coerceNumber(decision.entry_price);
  const plannedSL = coerceNumber(decision.stop_loss);
  const plannedTarget = coerceNumber(decision.target);
  const plannedQty = coerceNumber(decision.quantity);

  return (
    <div className="space-y-4">
      {veto && (
        <div className="rounded-lg border border-danger/40 bg-danger/5 p-4">
          <h3 className="text-sm font-semibold text-danger mb-2">Risk veto</h3>
          <div className="text-xs text-white">
            {coerceString((veto as Record<string, unknown>).reason) ??
              coerceString((veto as Record<string, unknown>).message) ??
              'Risk manager vetoed this decision.'}
          </div>
          <details className="mt-2 text-[11px]">
            <summary className="cursor-pointer text-muted hover:text-white">Full veto payload</summary>
            <JsonBlock value={veto} />
          </details>
        </div>
      )}

      <div className="bg-surface-light rounded-lg border border-border p-4">
        <h3 className="text-sm font-medium text-white mb-3">Planned vs executed</h3>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <Metric
            label="Planned action"
            value={
              decision.action ? (
                <StatusBadge status={String(decision.action)} />
              ) : (
                <span className="text-muted">-</span>
              )
            }
          />
          <Metric
            label="Planned qty"
            value={plannedQty != null ? plannedQty : <span className="text-muted">-</span>}
          />
          <Metric
            label="Planned entry"
            value={<Money value={plannedEntry} />}
          />
          <Metric
            label="Planned SL / Target"
            value={
              plannedSL != null || plannedTarget != null ? (
                <span className="text-xs">
                  {plannedSL != null ? plannedSL.toFixed(2) : '-'} /{' '}
                  {plannedTarget != null ? plannedTarget.toFixed(2) : '-'}
                </span>
              ) : (
                <span className="text-muted">-</span>
              )
            }
          />
          <Metric label="Fill price" value={<Money value={execution?.entry_fill_price ?? null} />} />
          <Metric
            label="Filled qty"
            value={
              execution?.entry_fill_qty != null ? (
                execution.entry_fill_qty
              ) : (
                <span className="text-muted">-</span>
              )
            }
          />
          <Metric
            label="Remaining qty"
            value={
              execution?.remaining_quantity != null ? (
                execution.remaining_quantity
              ) : (
                <span className="text-muted">-</span>
              )
            }
          />
          <Metric label="Entry notional" value={<Money value={execution?.entry_notional ?? null} />} />
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
          <span className="text-muted">Status</span>
          <StatusBadge
            status={execution?.status ?? 'missing'}
            label={execution?.status}
            tip={execution?.reason}
          />
          {execution?.reason && <span className="text-muted">{execution.reason}</span>}
        </div>
      </div>

      {trades.length > 0 && (
        <div className="bg-surface-light rounded-lg border border-border p-4">
          <h3 className="text-sm font-medium text-white mb-3">
            Trades <span className="text-muted font-normal">({trades.length})</span>
          </h3>
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="text-[11px] uppercase tracking-[0.15em] text-muted">
                <tr className="text-left">
                  <th className="pb-2">Time</th>
                  <th className="pb-2">Side</th>
                  <th className="pb-2">Qty</th>
                  <th className="pb-2">Price</th>
                  <th className="pb-2">Mode</th>
                  <th className="pb-2">Trade ID</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {trades.map((t, i) => {
                  const rec = t as Record<string, unknown>;
                  return (
                    <tr key={i} className="text-muted">
                      <td className="py-1.5">{formatIST(coerceString(rec.timestamp))}</td>
                      <td className="py-1.5">
                        <StatusBadge
                          status={coerceString(rec.side) ?? 'missing'}
                          label={coerceString(rec.side)}
                        />
                      </td>
                      <td className="py-1.5 font-mono">{String(rec.quantity ?? '-')}</td>
                      <td className="py-1.5 font-mono text-white">
                        {typeof rec.price === 'number' ? rec.price.toFixed(2) : '-'}
                      </td>
                      <td className="py-1.5">{coerceString(rec.mode) ?? '-'}</td>
                      <td className="py-1.5 font-mono text-[10px]">
                        {coerceString(rec.id) ?? '-'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {(pendingActions.length > 0 || monitorPlans.length > 0) && (
        <div className="bg-surface-light rounded-lg border border-border p-4">
          <h3 className="text-sm font-medium text-white mb-3">Follow-ups</h3>
          {pendingActions.length > 0 && (
            <div className="mb-3">
              <p className="text-[11px] uppercase tracking-[0.18em] text-muted mb-1.5">
                Pending actions
              </p>
              <div className="space-y-1.5">
                {pendingActions.map((e) => (
                  <details key={e.id} className="text-xs">
                    <summary className="cursor-pointer text-muted hover:text-white">
                      {formatIST(e.created_at)}
                      {e.symbol && <span className="ml-2 font-mono">{e.symbol}</span>}
                    </summary>
                    <JsonBlock value={e.payload} maxHeight="10rem" />
                  </details>
                ))}
              </div>
            </div>
          )}
          {monitorPlans.length > 0 && (
            <div>
              <p className="text-[11px] uppercase tracking-[0.18em] text-muted mb-1.5">
                Monitor plans
              </p>
              <div className="space-y-1.5">
                {monitorPlans.map((e) => (
                  <details key={e.id} className="text-xs">
                    <summary className="cursor-pointer text-muted hover:text-white">
                      {formatIST(e.created_at)}
                      {e.symbol && <span className="ml-2 font-mono">{e.symbol}</span>}
                    </summary>
                    <JsonBlock value={e.payload} maxHeight="10rem" />
                  </details>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {trades.length === 0 && !veto && (
        <p className="text-xs text-muted italic">No trades were executed from this debate.</p>
      )}
    </div>
  );
}
