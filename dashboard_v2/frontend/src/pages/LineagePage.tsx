import type { ReactNode } from 'react';
import { useSearchParams } from 'react-router';
import { useLineage } from '../api/hooks';
import LineageFlow from '../components/LineageFlow';
import StatusBadge from '../components/StatusBadge';

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' ? (value as Record<string, unknown>) : {};
}

function formatTimestamp(value: string | null | undefined) {
  if (!value) return 'Unknown time';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function formatMoney(value: unknown) {
  const num = Number(value ?? 0);
  if (!Number.isFinite(num)) return 'Rs 0.00';
  return `Rs ${num.toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function compactJson(value: unknown) {
  return JSON.stringify(value, null, 2);
}

export default function LineagePage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const params = {
    headline_id: searchParams.get('headline_id') || undefined,
    brief_id: searchParams.get('brief_id') || undefined,
    symbol: searchParams.get('symbol') || undefined,
    debate_id: searchParams.get('debate_id') || undefined,
    trade_id: searchParams.get('trade_id') || undefined,
  };

  const hasParams = Object.values(params).some(Boolean);
  const { data, isLoading, error } = useLineage(params);

  const applyParam = (key: keyof typeof params, value: string) => {
    const next = new URLSearchParams(searchParams);
    const normalized = key === 'symbol' ? value.trim().toUpperCase() : value.trim();
    if (normalized) next.set(key, normalized);
    else next.delete(key);
    setSearchParams(next);
  };

  return (
    <div>
      <h2 className="text-lg font-semibold text-white mb-4">Lineage</h2>

      <div className="grid gap-2 mb-4 md:grid-cols-2 xl:grid-cols-4">
        <SearchInput
          placeholder="Headline ID..."
          defaultValue={params.headline_id}
          onSubmit={(value) => applyParam('headline_id', value)}
        />
        <SearchInput
          placeholder="Symbol..."
          defaultValue={params.symbol}
          onSubmit={(value) => applyParam('symbol', value)}
        />
        <SearchInput
          placeholder="Debate ID..."
          defaultValue={params.debate_id}
          onSubmit={(value) => applyParam('debate_id', value)}
        />
        <SearchInput
          placeholder="Trade ID..."
          defaultValue={params.trade_id}
          onSubmit={(value) => applyParam('trade_id', value)}
        />
      </div>

      {!hasParams && (
        <p className="text-muted text-sm">
          Enter a headline, symbol, debate ID, or trade ID to trace the full chain from news to execution.
        </p>
      )}
      {isLoading && <div className="bg-surface-light rounded-lg border border-border h-40 animate-pulse" />}
      {error && <div className="text-danger text-sm">{error.message}</div>}

      {data && (
        <div className="space-y-4">
          <LineageFlow data={data} />

          <div className="pt-2">
            <h3 className="text-sm font-medium text-white mb-3">Underlying Evidence</h3>
            <div className="grid gap-3 xl:grid-cols-2">
              <EvidenceCard title="Raw Headline" present={!!data.raw_headline}>
                {data.raw_headline && (
                  <div className="text-xs text-muted space-y-2">
                    <p className="text-white text-sm">{String(data.raw_headline.title ?? '')}</p>
                    <p>{String(data.raw_headline.source ?? '')} · {formatTimestamp(String(data.raw_headline.fetched_at ?? ''))}</p>
                    {data.raw_headline.body ? <p>{String(data.raw_headline.body)}</p> : null}
                  </div>
                )}
              </EvidenceCard>

              <EvidenceCard title="Analysis Pipeline" present={data.analysis_runs.length > 0}>
                <div className="space-y-2">
                  {data.analysis_runs.map((run) => (
                    <div key={run.id} className="flex items-center gap-2 text-xs rounded border border-border/60 px-3 py-2">
                      <StatusBadge status={run.status} />
                      <span className="text-white">{run.stage}</span>
                      <span className="text-muted">{run.model}</span>
                      {run.latency_ms != null ? <span className="text-muted">{run.latency_ms.toFixed(0)}ms</span> : null}
                    </div>
                  ))}
                </div>
              </EvidenceCard>

              <EvidenceCard title="News Brief" present={!!data.brief}>
                {data.brief && (
                  <div className="space-y-2 text-xs">
                    <div className="flex flex-wrap gap-2">
                      {data.brief.direction ? <StatusBadge status={String(data.brief.direction)} /> : null}
                      {data.brief.event_type ? <span className="text-muted">{String(data.brief.event_type)}</span> : null}
                      {data.brief.time_sensitivity ? <span className="text-muted">{String(data.brief.time_sensitivity)}</span> : null}
                    </div>
                    {data.brief.tickers ? (
                      <p className="text-accent-light">{(data.brief.tickers as string[]).join(', ')}</p>
                    ) : null}
                    {data.brief.rationale ? <p className="text-muted">{String(data.brief.rationale)}</p> : null}
                    {data.brief.counter_considerations ? <p className="text-muted">Counter: {String(data.brief.counter_considerations)}</p> : null}
                  </div>
                )}
              </EvidenceCard>

              <EvidenceCard title="Signal Snapshots" present={data.signal_snapshots.length > 0}>
                <div className="space-y-2">
                  {data.signal_snapshots.map((snapshot, index) => (
                    <div key={`${snapshot.generated_at}-${index}`} className="rounded border border-border/60 px-3 py-2 text-xs text-muted">
                      <p>{formatTimestamp(snapshot.generated_at)}</p>
                      <p>
                        Tech: {String(snapshot.technical?.score ?? '-')} · Sent: {String(snapshot.sentiment?.score ?? '-')} · Brief:{' '}
                        {snapshot.last_brief_id ?? '-'}
                      </p>
                    </div>
                  ))}
                </div>
              </EvidenceCard>

              <EvidenceCard title="Debate Payload" present={!!data.debate}>
                {data.debate ? (
                  <details className="text-xs">
                    <summary className="cursor-pointer text-accent-light hover:underline">Show debate JSON</summary>
                    <pre className="mt-2 p-3 bg-surface rounded text-xs text-muted overflow-x-auto max-h-96">
                      {compactJson(data.debate)}
                    </pre>
                  </details>
                ) : null}
              </EvidenceCard>

              <EvidenceCard title="Executed Trades" present={data.trades.length > 0}>
                <div className="space-y-2">
                  {data.trades.map((trade, index) => {
                    const row = asRecord(trade);
                    return (
                      <div key={`${String(row.id ?? index)}`} className="rounded border border-border/60 px-3 py-2 text-xs text-muted">
                        <div className="flex flex-wrap items-center gap-2">
                          {row.side ? <StatusBadge status={String(row.side)} /> : null}
                          <span className="text-white">{String(row.symbol ?? '-')}</span>
                          <span>x{String(row.quantity ?? '-')}</span>
                          <span>@ {formatMoney(row.price)}</span>
                        </div>
                        <p className="mt-1">{formatTimestamp(String(row.timestamp ?? ''))}</p>
                      </div>
                    );
                  })}
                </div>
              </EvidenceCard>

              <EvidenceCard title={`Related Events (${data.events.length})`} present={data.events.length > 0}>
                <div className="space-y-2">
                  {data.events.slice(0, 12).map((event) => (
                    <div key={event.id} className="rounded border border-border/60 px-3 py-2 text-xs">
                      <div className="flex flex-wrap items-center gap-2">
                        <StatusBadge status={event.level} />
                        <span className="text-white">{event.event_type}</span>
                        <span className="text-muted">{formatTimestamp(event.created_at)}</span>
                      </div>
                      {event.payload ? (
                        <p className="mt-1 text-muted">{compactJson(event.payload).slice(0, 180)}</p>
                      ) : null}
                    </div>
                  ))}
                </div>
              </EvidenceCard>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

function SearchInput({
  placeholder,
  defaultValue,
  onSubmit,
}: {
  placeholder: string;
  defaultValue?: string;
  onSubmit: (value: string) => void;
}) {
  return (
    <input
      type="text"
      placeholder={placeholder}
      className="bg-surface-lighter text-white text-sm rounded px-3 py-1.5 border border-border"
      defaultValue={defaultValue}
      onKeyDown={(e) => {
        if (e.key === 'Enter') onSubmit((e.target as HTMLInputElement).value);
      }}
    />
  );
}

function EvidenceCard({
  title,
  present,
  children,
}: {
  title: string;
  present: boolean;
  children?: ReactNode;
}) {
  return (
    <div className={`bg-surface-light rounded-lg border p-3 ${present ? 'border-border' : 'border-border/30 opacity-50'}`}>
      <h4 className="text-xs font-medium text-white mb-2">{title}</h4>
      {present ? <div className="space-y-1">{children}</div> : <p className="text-xs text-muted">No data linked</p>}
    </div>
  );
}
