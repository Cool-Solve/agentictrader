import { Link } from 'react-router';
import { usePortfolio } from '../api/hooks';
import KpiCard from '../components/KpiCard';
import StatusBadge from '../components/StatusBadge';
import { AreaChart, Area, XAxis, YAxis, Tooltip, ResponsiveContainer } from 'recharts';
import type { PaperTransaction } from '../types';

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

export default function PortfolioPage() {
  const { data, isLoading, error } = usePortfolio();

  if (isLoading) return <div className="animate-pulse bg-surface-light h-40 rounded-lg" />;
  if (error) return <div className="text-danger text-sm">{error.message}</div>;
  if (!data) return null;

  const { current, positions, paper_transactions: transactions, snapshots } = data;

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
                {positions.map((pos) => (
                  <tr key={pos.symbol} className="border-b border-border/50">
                    <td className="px-4 py-2 font-medium text-white">{pos.symbol}</td>
                    <td className="px-4 py-2">{pos.side}</td>
                    <td className="px-4 py-2 font-mono">{Math.abs(pos.quantity)}</td>
                    <td className="px-4 py-2 font-mono">{pos.average_price.toFixed(2)}</td>
                    <td className="px-4 py-2 font-mono">{formatMaybePrice(pos.last_price)}</td>
                    <td className="px-4 py-2 font-mono">{formatMaybePrice(pos.stop_loss)}</td>
                    <td className="px-4 py-2 font-mono">{formatMaybePrice(pos.target)}</td>
                    <td className="px-4 py-2 font-mono">{formatMaybePrice(pos.active_trailing_stop)}</td>
                    <td className="px-4 py-2 text-muted">{formatExitPolicy(pos.exit_policy)}</td>
                    <td className="px-4 py-2 text-muted whitespace-nowrap">
                      {formatTimer(pos.age_minutes, pos.time_exit_minutes, pos.time_exit_remaining_minutes)}
                    </td>
                    <td className={`px-4 py-2 font-mono ${pos.unrealized_pnl >= 0 ? 'text-success' : 'text-danger'}`}>
                      {pos.unrealized_pnl.toFixed(2)}
                    </td>
                    <td className="px-4 py-2 font-mono">{(pos.exposure_share * 100).toFixed(1)}%</td>
                  </tr>
                ))}
              </tbody>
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
