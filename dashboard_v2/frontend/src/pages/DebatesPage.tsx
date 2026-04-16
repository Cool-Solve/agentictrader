import { Link } from 'react-router';
import { useDebates } from '../api/hooks';
import StatusBadge from '../components/StatusBadge';

export default function DebatesPage() {
  const { data, isLoading, error } = useDebates();

  if (isLoading) return <Skeleton />;
  if (error) return <div className="text-danger text-sm">{error.message}</div>;
  if (!data) return null;

  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">Debates</h2>

      {data.items.length === 0 ? (
        <p className="text-muted text-sm">No debates found.</p>
      ) : (
        <div className="bg-surface-light rounded-lg border border-border overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-muted uppercase tracking-wider">
                  <th className="px-4 py-3">Time</th>
                  <th className="px-4 py-3">Symbol</th>
                  <th className="px-4 py-3">Decision</th>
                  <th className="px-4 py-3">Confidence</th>
                  <th className="px-4 py-3">Turns</th>
                  <th className="px-4 py-3">Reasoning</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((d) => (
                  <tr key={d.debate_id} className="border-b border-border/50 hover:bg-surface-lighter/30">
                    <td className="px-4 py-3 text-xs text-muted whitespace-nowrap">
                      {new Date(d.created_at).toLocaleString('en-IN', {
                        timeZone: 'Asia/Kolkata',
                        hour: '2-digit',
                        minute: '2-digit',
                      })}
                    </td>
                    <td className="px-4 py-3 font-medium text-white">{d.symbol}</td>
                    <td className="px-4 py-3">
                      {d.decision_action ? <StatusBadge status={d.decision_action} /> : <span className="text-muted">-</span>}
                    </td>
                    <td className="px-4 py-3 font-mono">
                      {d.confidence != null ? `${(d.confidence * 100).toFixed(0)}%` : '-'}
                    </td>
                    <td className="px-4 py-3 font-mono">{d.transcript_count}</td>
                    <td className="px-4 py-3 text-xs text-muted max-w-xs truncate">
                      <Link to={`/debates/${d.debate_id}`} className="text-accent-light hover:underline">
                        {d.reasoning ?? 'View details'}
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}

function Skeleton() {
  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">Debates</h2>
      <div className="space-y-2">
        {[1, 2, 3].map((i) => (
          <div key={i} className="bg-surface-light rounded-lg border border-border h-12 animate-pulse" />
        ))}
      </div>
    </div>
  );
}
