import { useParams } from 'react-router';
import { useDebateDetail } from '../api/hooks';
import StatusBadge from '../components/StatusBadge';

const STAGES = ['analyst_bull', 'analyst_bear', 'researcher', 'risk_manager', 'portfolio_manager'];
const STAGE_LABELS: Record<string, string> = {
  analyst_bull: 'Bull Analyst',
  analyst_bear: 'Bear Analyst',
  researcher: 'Researcher',
  risk_manager: 'Risk Manager',
  portfolio_manager: 'Portfolio Manager',
};

export default function DebateDetailPage() {
  const { debateId } = useParams<{ debateId: string }>();
  const { data, isLoading, error } = useDebateDetail(debateId ?? null);

  if (isLoading) return <div className="animate-pulse bg-surface-light h-60 rounded-lg" />;
  if (error) return <div className="text-danger text-sm">{error.message}</div>;
  if (!data) return <p className="text-muted text-sm">Debate not found.</p>;

  const { summary, payload, tool_calls } = data;
  const transcript = (payload.transcript as Array<Record<string, unknown>>) || [];
  const decision = (payload.decision as Record<string, unknown>) || {};
  const toolCalls = Array.isArray(tool_calls) ? tool_calls : [];
  const rawStatus = payload.status;
  const status = typeof rawStatus === 'string' ? rawStatus : null;
  const rawFailureReason = payload.failure_reason;
  const failureReason = typeof rawFailureReason === 'string' ? rawFailureReason : null;
  const showInterruptedNotice = (status != null && status !== 'completed') || (transcript.length === 0 && toolCalls.length > 0);
  const interruptedMessage =
    failureReason ||
    (transcript.length === 0 && toolCalls.length > 0
      ? 'Tool calls were recorded, but the debate never persisted any stage output. This usually means the run was interrupted after tool execution.'
      : 'This debate is still running or ended before every stage wrote output.');

  return (
    <div>
      <div className="flex items-center gap-3 mb-4">
        <h2 className="text-lg font-semibold text-white">{summary.symbol}</h2>
        {summary.decision_action && <StatusBadge status={summary.decision_action} />}
        <span className="text-xs text-muted">
          {new Date(summary.created_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })}
        </span>
      </div>

      {showInterruptedNotice && (
        <div className="bg-surface-light rounded-lg border border-warning/40 p-4 mb-4">
          <p className="text-sm text-white">
            Debate status: <span className="font-medium capitalize">{status ?? 'incomplete'}</span>
          </p>
          <p className="text-xs text-muted mt-1">{interruptedMessage}</p>
        </div>
      )}

      {/* Decision Summary */}
      {Boolean(decision.action) && (
        <div className="bg-surface-light rounded-lg border border-border p-4 mb-4">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3 text-sm">
            <div>
              <span className="text-xs text-muted">Action</span>
              <p className="text-white font-medium">{String(decision.action)}</p>
            </div>
            <div>
              <span className="text-xs text-muted">Confidence</span>
              <p className="text-white font-mono">{Number(decision.confidence ?? 0) * 100}%</p>
            </div>
            <div>
              <span className="text-xs text-muted">Entry / SL / Target</span>
              <p className="text-white font-mono text-xs">
                {Number(decision.entry_price ?? 0).toFixed(2)} / {Number(decision.stop_loss ?? 0).toFixed(2)} / {Number(decision.target ?? 0).toFixed(2)}
              </p>
            </div>
            <div>
              <span className="text-xs text-muted">Quantity</span>
              <p className="text-white font-mono">{String(decision.quantity ?? '-')}</p>
            </div>
          </div>
          {Boolean(decision.reasoning) && (
            <p className="text-sm text-muted mt-3">{String(decision.reasoning)}</p>
          )}
        </div>
      )}

      {/* Debate Stages Stepper */}
      <div className="bg-surface-light rounded-lg border border-border p-4 mb-4">
        <h3 className="text-sm font-medium text-white mb-4">Debate Stages</h3>
        <div className="space-y-4">
          {STAGES.map((stage) => {
            const turn = transcript.find((t) => t.node === stage);
            const isComplete = !!turn;
            return (
              <div key={stage} className="flex gap-3">
                <div className="flex flex-col items-center">
                  <div
                    className={`w-3 h-3 rounded-full border-2 ${
                      isComplete ? 'bg-success border-success' : 'bg-transparent border-surface-lighter'
                    }`}
                  />
                  <div className="w-px flex-1 bg-surface-lighter" />
                </div>
                <div className="flex-1 pb-4">
                  <p className={`text-sm font-medium ${isComplete ? 'text-white' : 'text-muted'}`}>
                    {STAGE_LABELS[stage] ?? stage}
                  </p>
                  {turn && (
                    <div className="mt-1 text-xs text-muted">
                      {typeof turn.message === 'string' && (
                        <p className="whitespace-pre-wrap">{(turn.message as string).slice(0, 500)}</p>
                      )}
                    </div>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Tool Calls */}
      {toolCalls.length > 0 && (
        <div className="bg-surface-light rounded-lg border border-border p-4">
          <h3 className="text-sm font-medium text-white mb-3">Tool Calls ({toolCalls.length})</h3>
          <div className="space-y-2">
            {toolCalls.map((tc, i) => (
              <details key={i} className="text-xs">
                <summary className="cursor-pointer text-muted hover:text-white">
                  <span className="font-mono text-accent-light">{String(tc.name ?? 'unknown')}</span>
                  {tc.duration_ms != null && (
                    <span className="ml-2 text-muted">{Number(tc.duration_ms).toFixed(0)}ms</span>
                  )}
                  {Boolean(tc.cache_hit) && <span className="ml-2 text-success">cached</span>}
                  {Boolean(tc.error) && <span className="ml-2 text-danger">error</span>}
                </summary>
                <pre className="mt-1 p-2 bg-surface rounded text-xs text-muted overflow-x-auto max-h-40">
                  {JSON.stringify(tc, null, 2)}
                </pre>
              </details>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
