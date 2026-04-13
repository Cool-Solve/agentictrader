import { useTools } from '../api/hooks';

export default function ToolsPage() {
  const { data, isLoading, error } = useTools();

  if (isLoading) return <div className="animate-pulse bg-surface-light h-40 rounded-lg" />;
  if (error) return <div className="text-danger text-sm">{error.message}</div>;
  if (!data) return null;

  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">Tools</h2>

      {data.length === 0 ? (
        <p className="text-muted text-sm">No tool telemetry recorded.</p>
      ) : (
        <div className="bg-surface-light rounded-lg border border-border overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs text-muted uppercase tracking-wider">
                  <th className="px-4 py-3">Tool</th>
                  <th className="px-4 py-3">Calls</th>
                  <th className="px-4 py-3">Errors</th>
                  <th className="px-4 py-3">Cache Hits</th>
                  <th className="px-4 py-3">Avg Latency</th>
                  <th className="px-4 py-3">Providers</th>
                </tr>
              </thead>
              <tbody>
                {data.map((tool) => {
                  const errorRate = tool.calls > 0 ? (tool.error_count / tool.calls) * 100 : 0;
                  const cacheRate = tool.calls > 0 ? (tool.cache_hits / tool.calls) * 100 : 0;
                  return (
                    <tr key={tool.name} className="border-b border-border/50">
                      <td className="px-4 py-3 font-mono text-white">{tool.name}</td>
                      <td className="px-4 py-3 font-mono">{tool.calls}</td>
                      <td className="px-4 py-3 font-mono">
                        <span className={errorRate > 10 ? 'text-danger' : ''}>
                          {tool.error_count} ({errorRate.toFixed(0)}%)
                        </span>
                      </td>
                      <td className="px-4 py-3 font-mono">
                        {tool.cache_hits} ({cacheRate.toFixed(0)}%)
                      </td>
                      <td className="px-4 py-3 font-mono">
                        {tool.avg_duration_ms.toFixed(0)}ms
                      </td>
                      <td className="px-4 py-3 text-xs text-muted">
                        {tool.providers.join(', ') || '-'}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
