import type { ReactNode } from 'react';
import { Link, useSearchParams } from 'react-router';
import { useLineage } from '../api/hooks';
import LifecycleTimeline, {
  type DebateSkipInfo,
  deriveDebateSkipReason,
  lineageToPipelineInput,
} from '../components/LifecycleTimeline';
import LineageFlow from '../components/LineageFlow';
import { StageCell } from '../components/NewsPipelineTrail';
import { computePipelineStages, findActiveInFlightStage } from '../components/pipelineStages';
import StatusBadge from '../components/StatusBadge';
import type { LineageData } from '../types';

/** Strip HTML tags and decode common entities to produce plain text. */
function stripHtml(html: string): string {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  return doc.body.textContent ?? '';
}

function asRecord(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' ? (value as Record<string, unknown>) : {};
}

function asStringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .map((item) => (typeof item === 'string' ? item.trim() : String(item ?? '').trim()))
    .filter(Boolean);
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

function shorten(value: unknown, max = 220): string {
  const str = String(value ?? '').trim();
  if (!str) return '';
  if (str.length <= max) return str;
  return `${str.slice(0, max - 1).trimEnd()}…`;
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

  const isHeadlineMode = Boolean(params.headline_id && !params.debate_id && !params.trade_id);
  const useHeadlineView = Boolean(isHeadlineMode && data?.raw_headline);

  return (
    <div>
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-lg font-semibold text-white">Lineage</h2>
      </div>

      {useHeadlineView ? (
        <details className="mb-4 bg-surface-light rounded-lg border border-border">
          <summary className="cursor-pointer px-4 py-2 text-xs text-muted uppercase tracking-wide">
            Search another entry point
          </summary>
          <div className="grid gap-2 p-4 pt-0 md:grid-cols-2 xl:grid-cols-4">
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
        </details>
      ) : (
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
      )}

      {!hasParams && (
        <p className="text-muted text-sm">
          Enter a headline, symbol, debate ID, or trade ID to trace the full chain from news to execution.
        </p>
      )}
      {isLoading && <div className="bg-surface-light rounded-lg border border-border h-40 animate-pulse" />}
      {error && <div className="text-danger text-sm">{error.message}</div>}

      {data && useHeadlineView ? (
        <HeadlineView data={data} />
      ) : data ? (
        <LegacyView data={data} />
      ) : null}
    </div>
  );
}

function HeadlineView({ data }: { data: LineageData }) {
  const skipReason = deriveDebateSkipReason(data);
  const debateId =
    data.flow?.debate?.debate_id ??
    (data.debate ? String(asRecord(data.debate).debate_id ?? '') : '') ??
    data.debate_id ??
    '';
  const hasDebate = Boolean(data.debate);
  const hasTrades = (data.trades?.length ?? 0) > 0 || Boolean(data.flow?.execution?.veto);

  return (
    <div className="space-y-4">
      <NewsArticleHeader data={data} />
      <LineagePipelineTrail data={data} />
      <StatusStrip data={data} skipReason={skipReason} />
      <LifecycleTimeline data={data} debateSkipReason={skipReason} />
      {hasDebate ? <DebateSummaryCard data={data} debateId={String(debateId)} /> : null}
      {hasTrades ? <ExecutionSummaryCard data={data} /> : null}
      <RawDataDrawer data={data} />
    </div>
  );
}

function NewsArticleHeader({ data }: { data: LineageData }) {
  const headline = asRecord(data.raw_headline);
  const brief = data.brief ? asRecord(data.brief) : null;
  const title = String(headline.title ?? '').trim() || 'Untitled headline';
  const source = String(headline.source ?? '').trim();
  const url = String(headline.url ?? '').trim();
  const rawBody = String(headline.body ?? '').trim();
  const body = rawBody ? stripHtml(rawBody) : '';
  const fetchedAt = String(headline.fetched_at ?? '');
  const processedAt = String(headline.processed_at ?? '');

  const tickers = brief ? asStringArray(brief.tickers) : [];

  return (
    <article className="bg-surface-light rounded-lg border border-border p-5">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-2 text-xs text-muted uppercase tracking-wide">
          {source ? <span className="text-accent-light font-medium not-italic">{source}</span> : null}
          {fetchedAt ? <span>· fetched {formatTimestamp(fetchedAt)}</span> : null}
          {processedAt && processedAt !== fetchedAt ? (
            <span>· processed {formatTimestamp(processedAt)}</span>
          ) : null}
        </div>
        <h1 className="text-xl font-semibold text-white leading-snug">{title}</h1>
        {brief ? (
          <div className="flex flex-wrap items-center gap-2 pt-1">
            {brief.direction ? <StatusBadge status={String(brief.direction)} /> : null}
            {brief.event_type ? (
              <span className="inline-block px-2 py-0.5 rounded text-xs bg-surface-lighter text-muted">
                {String(brief.event_type)}
              </span>
            ) : null}
            {brief.time_sensitivity ? (
              <span className="inline-block px-2 py-0.5 rounded text-xs bg-surface-lighter text-muted">
                {String(brief.time_sensitivity)}
              </span>
            ) : null}
            {typeof brief.magnitude === 'number' ? (
              <span className="inline-block px-2 py-0.5 rounded text-xs bg-surface-lighter text-muted">
                magnitude {brief.magnitude}/5
              </span>
            ) : null}
            {tickers.length > 0 ? (
              <span className="text-xs text-accent-light">{tickers.join(' · ')}</span>
            ) : null}
          </div>
        ) : null}
      </header>

      {body ? (
        <details className="mt-4 group">
          <summary className="cursor-pointer list-none">
            <p className="text-sm text-white/90 leading-relaxed whitespace-pre-line line-clamp-4 group-open:line-clamp-none">
              {body}
            </p>
            <span className="mt-2 inline-block text-xs text-accent-light hover:underline group-open:hidden">
              Show full article →
            </span>
            <span className="mt-2 hidden text-xs text-accent-light hover:underline group-open:inline-block">
              Show less
            </span>
          </summary>
        </details>
      ) : null}

      {url ? (
        <div className="mt-4">
          <a
            href={url}
            target="_blank"
            rel="noreferrer"
            className="inline-block rounded border border-border px-3 py-1.5 text-xs text-accent-light hover:bg-surface-lighter"
          >
            Read original article ↗
          </a>
        </div>
      ) : null}
    </article>
  );
}

function LineagePipelineTrail({ data }: { data: LineageData }) {
  const stages = computePipelineStages(lineageToPipelineInput(data));
  return (
    <div className="bg-surface-light rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-stretch gap-1.5">
        {stages.map((stage, idx) => (
          <div key={stage.key} className="flex items-stretch">
            <StageCell stage={stage} />
            {idx < stages.length - 1 && (
              <div className="flex items-center px-1 text-muted text-xs select-none">→</div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

function StatusStrip({ data, skipReason }: { data: LineageData; skipReason: DebateSkipInfo | null }) {
  const chips: { label: string; status: string }[] = [];

  chips.push({ label: 'Ingested', status: 'ok' });

  const groq = data.analysis_runs.find((run) => run.stage === 'groq_gate');
  if (groq) {
    chips.push({ label: `GROQ ${groq.status}`, status: groq.status });
  }

  const gemini = data.analysis_runs.find((run) => run.stage === 'gemini_deep_pass');
  if (gemini) {
    const output = asRecord(gemini.output_payload);
    const direction = String(output.direction ?? '').trim();
    if (gemini.status === 'error') {
      chips.push({ label: 'Gemini error', status: 'error' });
    } else if (direction) {
      chips.push({ label: `Gemini ${direction}`, status: direction });
    } else {
      chips.push({ label: `Gemini ${gemini.status}`, status: gemini.status });
    }
  }

  if (data.trigger_event) {
    chips.push({ label: 'Debate triggered', status: 'triggered' });
  } else if (skipReason) {
    chips.push({
      label: `Debate skipped · ${skipReason.reason.toLowerCase()}`,
      status: skipReason.reason.toLowerCase().includes('limit') ? 'debate_limit' : 'missing',
    });
  } else {
    const inFlight = findActiveInFlightStage(computePipelineStages(lineageToPipelineInput(data)));
    if (inFlight) {
      const detail = inFlight.detail ? ` · ${inFlight.detail}` : '';
      chips.push({ label: `${inFlight.label}${detail}`, status: 'processing' });
    }
  }

  if (data.debate) {
    const decision = asRecord(asRecord(data.debate).decision);
    const action = String(decision.action ?? data.flow?.decision?.display_action ?? '').trim();
    if (action) chips.push({ label: action, status: action });
  }

  const executionStatus = data.flow?.execution?.status ?? '';
  if (executionStatus && executionStatus !== 'pending' && executionStatus !== 'none') {
    chips.push({ label: executionStatus.replace(/_/g, ' '), status: executionStatus });
  }

  return (
    <div className="bg-surface-light rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center gap-2">
        {chips.map((chip, idx) => (
          <div key={`${chip.label}-${idx}`} className="flex items-center gap-2">
            <StatusBadge status={chip.status} label={chip.label} />
            {idx < chips.length - 1 ? <span className="text-muted text-xs">→</span> : null}
          </div>
        ))}
      </div>
    </div>
  );
}

function DebateSummaryCard({ data, debateId }: { data: LineageData; debateId: string }) {
  const debate = asRecord(data.debate);
  const decision = asRecord(debate.decision);
  const verdict = asRecord(debate.risk_verdict);
  const action = String(decision.action ?? '').trim();
  const displayAction = String(data.flow?.decision?.display_action ?? action ?? '').trim() || '—';
  const confidence = decision.confidence;
  const confPct =
    typeof confidence === 'number' && Number.isFinite(confidence)
      ? `${Math.round(confidence * 100)}%`
      : '—';
  const reasoning = String(decision.reasoning ?? '').trim();
  const bull = String(debate.bull_case ?? '').trim();
  const bear = String(debate.bear_case ?? '').trim();
  const verdictReasons = asStringArray(verdict.reasons);

  return (
    <section className="bg-surface-light rounded-lg border border-border p-4 space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="text-sm font-medium text-white">Debate summary</h3>
        <StatusBadge status={action || displayAction} label={displayAction} />
        <span className="text-xs text-muted">confidence {confPct}</span>
        {debateId ? (
          <Link
            to={`/debates/${debateId}`}
            className="ml-auto inline-block rounded border border-border px-3 py-1 text-xs text-accent-light hover:bg-surface-lighter"
          >
            View full debate →
          </Link>
        ) : null}
      </div>

      <div className="grid gap-3 md:grid-cols-2">
        <div className="rounded border border-border/60 p-3">
          <p className="text-xs uppercase tracking-wide text-success mb-1">Bull case</p>
          <p className="text-xs text-white/90 leading-relaxed">
            {shorten(bull, 360) || <span className="text-muted">—</span>}
          </p>
        </div>
        <div className="rounded border border-border/60 p-3">
          <p className="text-xs uppercase tracking-wide text-danger mb-1">Bear case</p>
          <p className="text-xs text-white/90 leading-relaxed">
            {shorten(bear, 360) || <span className="text-muted">—</span>}
          </p>
        </div>
      </div>

      {reasoning ? (
        <div>
          <p className="text-xs uppercase tracking-wide text-muted mb-1">Decision reasoning</p>
          <p className="text-xs text-white/90 leading-relaxed">{reasoning}</p>
        </div>
      ) : null}

      <div className="grid gap-2 text-xs md:grid-cols-4">
        {decision.quantity != null ? (
          <Kv label="Quantity" value={String(decision.quantity)} />
        ) : null}
        {decision.entry_price != null ? (
          <Kv label="Entry" value={formatMoney(decision.entry_price)} />
        ) : null}
        {decision.stop_loss != null ? (
          <Kv label="Stop loss" value={formatMoney(decision.stop_loss)} />
        ) : null}
        {decision.target != null ? (
          <Kv label="Target" value={formatMoney(decision.target)} />
        ) : null}
      </div>

      {Object.keys(verdict).length > 0 ? (
        <div className="rounded border border-border/60 p-3 text-xs">
          <div className="flex items-center gap-2 mb-1">
            <StatusBadge status={verdict.allowed ? 'ok' : 'vetoed'} />
            <span className="text-white font-medium">Risk verdict</span>
          </div>
          {verdict.summary ? <p className="text-muted">{String(verdict.summary)}</p> : null}
          {verdictReasons.length > 0 ? (
            <p className="mt-1 text-muted">Reasons: {verdictReasons.join('; ')}</p>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}

function ExecutionSummaryCard({ data }: { data: LineageData }) {
  const trades = data.trades ?? [];
  const veto = data.flow?.execution?.veto ?? null;

  return (
    <section className="bg-surface-light rounded-lg border border-border p-4 space-y-3">
      <h3 className="text-sm font-medium text-white">Execution</h3>

      {veto ? (
        <div className="rounded border border-warning/40 bg-warning/10 p-3 text-xs text-warning">
          <p className="font-medium">Risk-vetoed: {String(asRecord(veto).summary ?? 'trade blocked')}</p>
          {asStringArray(asRecord(veto).reasons).length > 0 ? (
            <p className="mt-1 opacity-90">
              {asStringArray(asRecord(veto).reasons).join('; ')}
            </p>
          ) : null}
        </div>
      ) : null}

      {trades.length === 0 && !veto ? (
        <p className="text-xs text-muted">No trades recorded.</p>
      ) : null}

      {trades.length > 0 ? (
        <div className="space-y-2">
          {trades.map((trade, index) => {
            const row = asRecord(trade);
            const side = String(row.side ?? '');
            const qty = row.quantity;
            const price = row.price;
            const notional =
              typeof qty === 'number' && typeof price === 'number' ? qty * price : null;
            return (
              <div
                key={String(row.id ?? index)}
                className="rounded border border-border/60 px-3 py-2 text-xs flex flex-wrap items-center gap-x-3 gap-y-1"
              >
                {side ? <StatusBadge status={side} /> : null}
                <span className="text-white font-medium">{String(row.symbol ?? '-')}</span>
                <span className="text-muted">x{String(qty ?? '-')}</span>
                <span className="text-muted">@ {formatMoney(price)}</span>
                {notional != null ? (
                  <span className="text-muted">· {formatMoney(notional)}</span>
                ) : null}
                {row.mode ? (
                  <span className="inline-block px-2 py-0.5 rounded bg-surface-lighter text-muted">
                    {String(row.mode)}
                  </span>
                ) : null}
                <span className="ml-auto text-muted">
                  {formatTimestamp(String(row.timestamp ?? ''))}
                </span>
              </div>
            );
          })}
        </div>
      ) : null}
    </section>
  );
}

function Kv({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="rounded border border-border/60 px-3 py-2">
      <p className="text-[10px] uppercase tracking-wide text-muted">{label}</p>
      <p className="text-white">{value}</p>
    </div>
  );
}

function RawDataDrawer({ data }: { data: LineageData }) {
  return (
    <details className="bg-surface-light rounded-lg border border-border">
      <summary className="cursor-pointer px-4 py-2 text-xs text-muted uppercase tracking-wide">
        Advanced · flow diagram & raw payloads
      </summary>
      <div className="p-4 pt-0 space-y-4">
        <LineageFlow data={data} />
        <EvidenceGrid data={data} />
      </div>
    </details>
  );
}

function LegacyView({ data }: { data: LineageData }) {
  return (
    <div className="space-y-4">
      <LineageFlow data={data} />

      <div className="pt-2">
        <h3 className="text-sm font-medium text-white mb-3">Underlying Evidence</h3>
        <EvidenceGrid data={data} />
      </div>
    </div>
  );
}

function EvidenceGrid({ data }: { data: LineageData }) {
  return (
    <div className="grid gap-3 xl:grid-cols-2">
      <EvidenceCard title="Raw Headline" present={!!data.raw_headline}>
        {data.raw_headline && (
          <div className="text-xs text-muted space-y-2">
            <p className="text-white text-sm">{String(data.raw_headline.title ?? '')}</p>
            <p>
              {String(data.raw_headline.source ?? '')} ·{' '}
              {formatTimestamp(String(data.raw_headline.fetched_at ?? ''))}
            </p>
            {data.raw_headline.body ? <p>{String(data.raw_headline.body)}</p> : null}
          </div>
        )}
      </EvidenceCard>

      <EvidenceCard title="Analysis Pipeline" present={data.analysis_runs.length > 0}>
        <div className="space-y-2">
          {data.analysis_runs.map((run) => {
            const output = asRecord(run.output_payload);
            const matchedSymbols = asStringArray(output.matched_symbols);
            const briefPayload = asRecord(output.brief);
            const briefTickers = asStringArray(briefPayload.tickers);

            return (
              <div key={run.id} className="rounded border border-border/60 px-3 py-2 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={run.status} />
                  <span className="text-white">{run.stage}</span>
                  <span className="text-muted">{run.model}</span>
                  {run.latency_ms != null ? (
                    <span className="text-muted">{run.latency_ms.toFixed(0)}ms</span>
                  ) : null}
                </div>
                {matchedSymbols.length > 0 ? (
                  <p className="mt-1 text-muted">Gate matched: {matchedSymbols.join(', ')}</p>
                ) : null}
                {briefTickers.length > 0 ? (
                  <p className="mt-1 text-muted">Stored brief ticker(s): {briefTickers.join(', ')}</p>
                ) : null}
              </div>
            );
          })}
        </div>
      </EvidenceCard>

      <EvidenceCard title="News Brief" present={!!data.brief}>
        {data.brief && (
          <div className="space-y-2 text-xs">
            <div className="flex flex-wrap gap-2">
              {data.brief.direction ? <StatusBadge status={String(data.brief.direction)} /> : null}
              {data.brief.event_type ? (
                <span className="text-muted">{String(data.brief.event_type)}</span>
              ) : null}
              {data.brief.time_sensitivity ? (
                <span className="text-muted">{String(data.brief.time_sensitivity)}</span>
              ) : null}
            </div>
            {data.brief.tickers ? (
              <p className="text-accent-light">{(data.brief.tickers as string[]).join(', ')}</p>
            ) : null}
            {data.brief.rationale ? (
              <p className="text-muted">{String(data.brief.rationale)}</p>
            ) : null}
            {data.brief.counter_considerations ? (
              <p className="text-muted">Counter: {String(data.brief.counter_considerations)}</p>
            ) : null}
          </div>
        )}
      </EvidenceCard>

      <EvidenceCard title="Signal Snapshots" present={data.signal_snapshots.length > 0}>
        <div className="space-y-2">
          {data.signal_snapshots.map((snapshot, index) => (
            <div
              key={`${snapshot.generated_at}-${index}`}
              className="rounded border border-border/60 px-3 py-2 text-xs text-muted"
            >
              <p>{formatTimestamp(snapshot.generated_at)}</p>
              <p>
                Tech: {String(snapshot.technical?.score ?? '-')} · Sent:{' '}
                {String(snapshot.sentiment?.score ?? '-')} · Brief: {snapshot.last_brief_id ?? '-'}
              </p>
            </div>
          ))}
        </div>
      </EvidenceCard>

      <EvidenceCard title="Debate Payload" present={!!data.debate}>
        {data.debate ? (
          <details className="text-xs">
            <summary className="cursor-pointer text-accent-light hover:underline">
              Show debate JSON
            </summary>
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
              <div
                key={`${String(row.id ?? index)}`}
                className="rounded border border-border/60 px-3 py-2 text-xs text-muted"
              >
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
    <div
      className={`bg-surface-light rounded-lg border p-3 ${
        present ? 'border-border' : 'border-border/30 opacity-50'
      }`}
    >
      <h4 className="text-xs font-medium text-white mb-2">{title}</h4>
      {present ? <div className="space-y-1">{children}</div> : <p className="text-xs text-muted">No data linked</p>}
    </div>
  );
}
