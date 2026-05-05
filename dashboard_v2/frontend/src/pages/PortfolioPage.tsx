import { useMemo, useState } from 'react';
import { Link } from 'react-router';
import { usePortfolio, useQuotes } from '../api/hooks';
import { useAdjustCash } from '../api/mutations';
import KpiCard from '../components/KpiCard';
import ConfirmDialog from '../components/ConfirmDialog';
import LivePriceCell from '../components/LivePriceCell';
import StatusBadge from '../components/StatusBadge';
import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer } from 'recharts';
import type { PaperTransaction, Quote } from '../types';

function formatCurrency(value: number) {
  return `Rs ${value.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function formatSignedCurrency(value: number) {
  const sign = value >= 0 ? '+' : '-';
  return `${sign}${formatCurrency(Math.abs(value))}`;
}

function formatMaybePrice(value: number | null | undefined) {
  if (value === null || value === undefined) return '-';
  return value.toFixed(2);
}

function formatExitPolicy(value: string | undefined) {
  if (!value) return 'hard_target';
  return value
    .split('_')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function formatTimer(ageMinutes: number | null, timeExitMinutes: number | null | undefined, remainingMinutes: number | null | undefined) {
  if (ageMinutes === null && !timeExitMinutes) return '-';
  if (!timeExitMinutes) return `${Math.round(ageMinutes ?? 0)}m`;
  return `${Math.round(ageMinutes ?? 0)}m / ${Math.round(timeExitMinutes)}m (${Math.round(remainingMinutes ?? 0)}m left)`;
}

function formatTradeTime(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function tradeReasonLabel(transaction: PaperTransaction) {
  if (transaction.reason_source === 'exit_event') return 'Exit trigger';
  if (transaction.reason_source === 'debate') return 'Decision thesis';
  return 'Reason';
}

/** Return the best available live price for a position, plus a staleness flag.
 *  `quotesLoaded` distinguishes "quotes haven't arrived yet" from "quotes arrived but are stale". */
function livePrice(pos: { last_price: number | null; average_price: number }, quote: Quote | undefined, quotesLoaded: boolean) {
  // Quote with a real price — mark stale only when the feed couldn't reach the market
  if (quote?.last_price != null) {
    const stale = quote.source === 'stale_cache' || quote.source === 'missing';
    return { price: quote.last_price, stale };
  }
  // No quote at all, or quote returned null — fall back to position data
  // Only flag stale if quotes have actually been fetched (not just loading)
  if (pos.last_price != null) return { price: pos.last_price, stale: quotesLoaded };
  return { price: pos.average_price, stale: quotesLoaded };
}

export default function PortfolioPage() {
  const { data, isLoading, error } = usePortfolio();
  const adjustCash = useAdjustCash();
  const [cashOpen, setCashOpen] = useState(false);
  const [cashAmount, setCashAmount] = useState('');
  const [cashNote, setCashNote] = useState('');
  const [confirmAction, setConfirmAction] = useState<'deposit' | 'withdraw' | null>(null);

  // Fetch live quotes for all open position symbols (refreshes every 10s)
  const positionSymbols = useMemo(() => (data?.positions ?? []).map((p) => p.symbol), [data?.positions]);
  const { data: quotesResp, isFetched: quotesLoaded } = useQuotes(positionSymbols);
  const quotesMap = useMemo(() => {
    const map = new Map<string, Quote>();
    for (const q of quotesResp?.quotes ?? []) map.set(q.symbol, q);
    return map;
  }, [quotesResp]);

  if (isLoading) return <div className="animate-pulse bg-surface-light h-40 rounded-lg" />;
  if (error) return <div className="text-danger text-sm">{error.message}</div>;
  if (!data) return null;

  const { current, positions, paper_transactions: transactions, snapshots } = data;

  const parsedAmount = parseFloat(cashAmount);
  const validAmount = !Number.isNaN(parsedAmount) && parsedAmount > 0;

  function submitAdjustment() {
    if (!confirmAction || !validAmount) return;
    adjustCash.mutate(
      { amount: parsedAmount, type: confirmAction, note: cashNote },
      {
        onSuccess: () => {
          setCashAmount('');
          setCashNote('');
          setConfirmAction(null);
        },
        onSettled: () => setConfirmAction(null),
      },
    );
  }

  const chartData = snapshots.map((s) => ({
    time: new Date(s.timestamp!).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit', timeZone: 'Asia/Kolkata' }),
    equity: s.equity,
    day_pnl: s.day_pnl,
  }));

  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">Portfolio</h2>

      {/* Summary */}
      <div className="grid grid-cols-2 md:grid-cols-5 gap-3 mb-6">
        <KpiCard label="Cash" value={`Rs ${current.cash.toFixed(2)}`} />
        <KpiCard label="Equity" value={`Rs ${current.equity.toFixed(2)}`} />
        <KpiCard label="Day P&L" value={`Rs ${current.day_pnl.toFixed(2)}`} />
        <KpiCard label="Realized" value={`Rs ${current.realized_pnl.toFixed(2)}`} />
        <KpiCard label="Unrealized" value={`Rs ${current.unrealized_pnl.toFixed(2)}`} />
      </div>

      {/* Adjust Cash */}
      <div className="bg-surface-light rounded-lg border border-border mb-6">
        <button
          onClick={() => setCashOpen(!cashOpen)}
          className="w-full flex items-center justify-between px-4 py-3 text-sm font-medium text-white hover:bg-surface-lighter/30"
        >
          <span>Adjust Cash</span>
          <span className="text-muted text-xs">{cashOpen ? '[-]' : '[+]'}</span>
        </button>
        {cashOpen && (
          <div className="px-4 pb-4 border-t border-border pt-3">
            <div className="flex flex-col sm:flex-row gap-3 items-start sm:items-end">
              <div className="flex-1 min-w-0">
                <label className="text-xs text-muted block mb-1">Amount (Rs)</label>
                <input
                  type="number"
                  min="0"
                  step="1000"
                  placeholder="e.g. 50000"
                  value={cashAmount}
                  onChange={(e) => setCashAmount(e.target.value)}
                  className="w-full bg-surface text-white text-sm rounded px-3 py-2 border border-border"
                />
              </div>
              <div className="flex-1 min-w-0">
                <label className="text-xs text-muted block mb-1">Note (optional)</label>
                <input
                  type="text"
                  placeholder="Reason for adjustment"
                  value={cashNote}
                  onChange={(e) => setCashNote(e.target.value)}
                  className="w-full bg-surface text-white text-sm rounded px-3 py-2 border border-border"
                />
              </div>
              <div className="flex gap-2 shrink-0">
                <button
                  disabled={!validAmount || adjustCash.isPending}
                  onClick={() => setConfirmAction('deposit')}
                  className="px-4 py-2 text-sm rounded font-medium bg-accent/20 text-accent-light hover:bg-accent/30 disabled:opacity-40"
                >
                  Deposit
                </button>
                <button
                  disabled={!validAmount || adjustCash.isPending}
                  onClick={() => setConfirmAction('withdraw')}
                  className="px-4 py-2 text-sm rounded font-medium bg-danger/20 text-danger hover:bg-danger/30 disabled:opacity-40"
                >
                  Withdraw
                </button>
              </div>
            </div>
            {adjustCash.isPending && (
              <p className="text-xs text-muted mt-2">Submitting adjustment...</p>
            )}
            {adjustCash.isError && (
              <p className="text-xs text-danger mt-2">{adjustCash.error.message}</p>
            )}
            {adjustCash.isSuccess && (
              <p className="text-xs text-success mt-2">
                Cash adjusted successfully.
              </p>
            )}
          </div>
        )}
      </div>

      <ConfirmDialog
        open={confirmAction !== null}
        title={confirmAction === 'deposit' ? 'Confirm Deposit' : 'Confirm Withdrawal'}
        message={
          confirmAction === 'deposit'
            ? `Add Rs ${parsedAmount?.toLocaleString('en-IN') ?? 0} to the portfolio cash balance?`
            : `Remove Rs ${parsedAmount?.toLocaleString('en-IN') ?? 0} from the portfolio cash balance?`
        }
        confirmLabel={confirmAction === 'deposit' ? 'Deposit' : 'Withdraw'}
        danger={confirmAction === 'withdraw'}
        onConfirm={submitAdjustment}
        onCancel={() => setConfirmAction(null)}
      />

      {/* Equity Curve */}
      {chartData.length > 1 && (
        <div className="bg-surface-light rounded-lg border border-border p-4 mb-6">
          <h3 className="text-sm font-medium text-white mb-3">Equity Curve</h3>
          <ResponsiveContainer width="100%" height={200}>
            <AreaChart data={chartData}>
              <defs>
                <linearGradient id="eqGrad" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.3} />
                  <stop offset="95%" stopColor="#3b82f6" stopOpacity={0} />
                </linearGradient>
              </defs>
              <XAxis dataKey="time" tick={{ fontSize: 10, fill: '#94a3b8' }} />
              <YAxis tick={{ fontSize: 10, fill: '#94a3b8' }} domain={['dataMin - 100', 'dataMax + 100']} />
              <Tooltip contentStyle={{ backgroundColor: '#1e293b', border: '1px solid #475569', fontSize: 12 }} />
              <Area type="monotone" dataKey="equity" stroke="#3b82f6" fill="url(#eqGrad)" />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      )}

      {/* Positions Table */}
      <div className="bg-surface-light rounded-lg border border-border overflow-hidden mb-6">
        <h3 className="text-sm font-medium text-white px-4 py-3 border-b border-border">
          Open Positions ({positions.length})
        </h3>
        {positions.length === 0 ? (
          <p className="text-muted text-sm p-4">No open positions.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-muted uppercase tracking-wider">
                  <th className="px-4 py-2">Symbol</th>
                  <th className="px-4 py-2">Side</th>
                  <th className="px-4 py-2">Qty</th>
                  <th className="px-4 py-2">Avg Price</th>
                  <th className="px-4 py-2">Last Price</th>
                  <th className="px-4 py-2">Current Value</th>
                  <th className="px-4 py-2">Stop</th>
                  <th className="px-4 py-2">Target</th>
                  <th className="px-4 py-2">Trail</th>
                  <th className="px-4 py-2">Exit Policy</th>
                  <th className="px-4 py-2">Age / Timer</th>
                  <th className="px-4 py-2">Unrealized P&L</th>
                  <th className="px-4 py-2">Exposure</th>
                </tr>
              </thead>
              <tbody>
                {positions.map((pos) => {
                  const quote = quotesMap.get(pos.symbol);
                  const { price: curPrice, stale } = livePrice(pos, quote, quotesLoaded);
                  const qty = Math.abs(pos.quantity);
                  const curValue = curPrice * qty;
                  const invested = pos.average_price * qty;
                  const pnl = curValue - invested;
                  return (
                    <tr key={pos.symbol} className="border-b border-border/50">
                      <td className="px-4 py-2 font-medium">
                        <Link to={`/stock/${pos.symbol}`} className="text-accent-light hover:underline">
                          {pos.symbol}
                        </Link>
                      </td>
                      <td className="px-4 py-2">{pos.side}</td>
                      <td className="px-4 py-2 font-mono">{qty}</td>
                      <td className="px-4 py-2 font-mono">{pos.average_price.toFixed(2)}</td>
                      <td className="px-4 py-2">
                        <LivePriceCell quote={quote ?? null} fallbackPrice={pos.last_price} />
                        {stale && <span className="block text-[10px] text-yellow-400" title="Live price unavailable — showing last known price">stale</span>}
                      </td>
                      <td className="px-4 py-2 font-mono">
                        {formatCurrency(curValue)}
                        {stale && <span className="block text-[10px] text-yellow-400">stale</span>}
                      </td>
                      <td className="px-4 py-2 font-mono">{formatMaybePrice(pos.stop_loss)}</td>
                      <td className="px-4 py-2 font-mono">{formatMaybePrice(pos.target)}</td>
                      <td className="px-4 py-2 font-mono">{formatMaybePrice(pos.active_trailing_stop)}</td>
                      <td className="px-4 py-2 text-muted">{formatExitPolicy(pos.exit_policy)}</td>
                      <td className="px-4 py-2 text-muted whitespace-nowrap">
                        {formatTimer(pos.age_minutes, pos.time_exit_minutes, pos.time_exit_remaining_minutes)}
                      </td>
                      <td className={`px-4 py-2 font-mono ${pnl >= 0 ? 'text-success' : 'text-danger'}`}>
                        {pnl >= 0 ? '+' : ''}{pnl.toFixed(2)}
                      </td>
                      <td className="px-4 py-2 font-mono">{(pos.exposure_share * 100).toFixed(1)}%</td>
                    </tr>
                  );
                })}
              </tbody>
              <tfoot>
                {(() => {
                  let totalInvested = 0;
                  let totalCurValue = 0;
                  let anyStale = false;
                  for (const pos of positions) {
                    const quote = quotesMap.get(pos.symbol);
                    const { price: curPrice, stale } = livePrice(pos, quote, quotesLoaded);
                    const qty = Math.abs(pos.quantity);
                    totalInvested += pos.average_price * qty;
                    totalCurValue += curPrice * qty;
                    if (stale) anyStale = true;
                  }
                  const totalPnl = totalCurValue - totalInvested;
                  const pnlPct = totalInvested > 0 ? (totalPnl / totalInvested) * 100 : 0;
                  return (
                    <tr className="border-t-2 border-border bg-surface/50">
                      <td className="px-4 py-4" colSpan={13}>
                        <div className="flex items-center gap-6 flex-wrap">
                          <div>
                            <div className="text-[10px] text-muted uppercase tracking-wider mb-1">Invested</div>
                            <div className="text-white font-semibold font-mono">{formatCurrency(totalInvested)}</div>
                          </div>
                          <div className="text-muted text-lg font-light select-none">&rarr;</div>
                          <div>
                            <div className="text-[10px] text-muted uppercase tracking-wider mb-1">Current Value</div>
                            <div className="text-white font-semibold font-mono">{formatCurrency(totalCurValue)}</div>
                          </div>
                          <div className="text-muted text-lg font-light select-none">=</div>
                          <div>
                            <div className="text-[10px] text-muted uppercase tracking-wider mb-1">Unrealized P&L</div>
                            <div className={`font-semibold font-mono ${totalPnl >= 0 ? 'text-success' : 'text-danger'}`}>
                              {totalPnl >= 0 ? '+' : ''}{totalPnl.toFixed(2)}
                              <span className="ml-1.5 text-xs font-normal">({pnlPct >= 0 ? '+' : ''}{pnlPct.toFixed(2)}%)</span>
                            </div>
                          </div>
                          {anyStale && (
                            <span className="text-[10px] text-yellow-400 ml-auto" title="Some prices are stale — live feed may be down">
                              Live prices unavailable
                            </span>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })()}
              </tfoot>
            </table>
          </div>
        )}
      </div>

      {/* Trade History */}
      <div className="bg-surface-light rounded-lg border border-border overflow-hidden">
        <div className="px-4 py-3 border-b border-border">
          <h3 className="text-sm font-medium text-white">Trade History ({transactions.length})</h3>
          <p className="text-xs text-muted mt-1">Every recorded paper buy and sell, plus the reason when it was captured.</p>
        </div>
        {transactions.length === 0 ? (
          <p className="text-muted text-sm p-4">No paper trades recorded yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-muted uppercase tracking-wider">
                  <th className="px-4 py-3">Time</th>
                  <th className="px-4 py-3">Symbol</th>
                  <th className="px-4 py-3">Action</th>
                  <th className="px-4 py-3">Qty</th>
                  <th className="px-4 py-3">Price</th>
                  <th className="px-4 py-3">Cash Effect</th>
                  <th className="px-4 py-3 min-w-[20rem]">Why</th>
                </tr>
              </thead>
              <tbody>
                {transactions.map((transaction) => (
                  <tr key={transaction.id} className="border-b border-border/50 hover:bg-surface-lighter/30 align-top">
                    <td className="px-4 py-3 text-xs text-muted whitespace-nowrap">{formatTradeTime(transaction.timestamp)}</td>
                    <td className="px-4 py-3 font-medium text-white">{transaction.symbol}</td>
                    <td className="px-4 py-3">
                      <StatusBadge status={transaction.side} />
                    </td>
                    <td className="px-4 py-3 font-mono">{transaction.quantity}</td>
                    <td className="px-4 py-3 font-mono">{formatCurrency(transaction.price)}</td>
                    <td className={`px-4 py-3 font-mono ${transaction.net_cash_effect >= 0 ? 'text-success' : 'text-danger'}`}>
                      {formatSignedCurrency(transaction.net_cash_effect)}
                    </td>
                    <td className="px-4 py-3">
                      <p className="text-[11px] uppercase tracking-wider text-muted mb-1">{tradeReasonLabel(transaction)}</p>
                      <p className="text-sm text-white whitespace-normal leading-relaxed">
                        {transaction.reason ?? 'No reason recorded for this trade yet.'}
                      </p>
                      <div className="mt-2 flex flex-wrap gap-3 text-xs">
                        {transaction.debate_id && (
                          <Link to={`/debates/${transaction.debate_id}`} className="text-accent-light hover:underline">
                            Open debate
                          </Link>
                        )}
                        <Link to={`/lineage?trade_id=${transaction.id}`} className="text-accent-light hover:underline">
                          View lineage
                        </Link>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
