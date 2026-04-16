import { useMemo, useState } from 'react';
import { Link, useParams } from 'react-router';
import {
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { useStockCandles, useStockDetail } from '../api/hooks';
import { useRefreshStockTool } from '../api/mutations';
import ConfirmDialog from '../components/ConfirmDialog';
import LivePriceCell from '../components/LivePriceCell';
import StatusBadge from '../components/StatusBadge';
import type { Candle, StockDetail, ToolCacheEntry } from '../types';

const EXPENSIVE_TOOLS = new Set(['chart_vision', 'web_search']);

const SECTIONS: { id: string; label: string }[] = [
  { id: 'overview', label: 'Overview' },
  { id: 'chart', label: 'Price Chart' },
  { id: 'technical', label: 'Technical' },
  { id: 'sentiment', label: 'News & Sentiment' },
  { id: 'options', label: 'Options & Microstructure' },
  { id: 'calendar', label: 'Corporate Actions' },
  { id: 'risk', label: 'Risk' },
  { id: 'vision', label: 'Chart Vision' },
  { id: 'research', label: 'Web Research' },
  { id: 'backtest', label: 'Backtest' },
  { id: 'debate', label: 'Latest Debate' },
];

export default function StockDetailPage() {
  const { symbol: rawSymbol } = useParams<{ symbol: string }>();
  const symbol = (rawSymbol ?? '').toUpperCase() || null;
  const { data, isLoading, error } = useStockDetail(symbol);
  const { data: candles } = useStockCandles(symbol, 120);
  const refreshTool = useRefreshStockTool(symbol ?? '');
  const [confirmTool, setConfirmTool] = useState<string | null>(null);

  if (!symbol) return <p className="text-muted text-sm">No symbol.</p>;
  if (isLoading && !data) return <div className="animate-pulse bg-surface-light h-60 rounded-lg" />;
  if (error) return <div className="text-danger text-sm">{(error as Error).message}</div>;
  if (!data) return <p className="text-muted text-sm">No data.</p>;

  const onRefresh = (tool: string, confirmed = false) => {
    if (EXPENSIVE_TOOLS.has(tool) && !confirmed) {
      setConfirmTool(tool);
      return;
    }
    refreshTool.mutate({ tool, confirmed });
  };

  return (
    <div className="flex gap-6">
      <nav className="hidden md:block w-44 flex-shrink-0 sticky top-4 self-start">
        <ul className="space-y-1">
          {SECTIONS.map((s) => (
            <li key={s.id}>
              <a
                href={`#${s.id}`}
                className="block text-xs text-muted hover:text-white py-1.5 px-2 rounded hover:bg-surface-lighter"
              >
                {s.label}
              </a>
            </li>
          ))}
        </ul>
      </nav>

      <div className="flex-1 min-w-0 space-y-6">
        <Header data={data} />

        <Section id="overview" title="Overview" hint={data.refresh_hints.fundamentals}>
          <OverviewCard data={data} onRefresh={onRefresh} pending={refreshTool.isPending} />
        </Section>

        <Section id="chart" title="Price Chart">
          <PriceChart candles={candles?.candles ?? []} />
        </Section>

        <Section id="technical" title="Technical">
          <KeyValueCard payload={data.signal.snapshots[0]?.technical ?? null} />
        </Section>

        <Section id="sentiment" title="News & Sentiment" hint={data.refresh_hints.fundamentals}>
          <SentimentCard data={data} />
        </Section>

        <Section
          id="options"
          title="Options & Microstructure"
          hint={data.refresh_hints.options_chain}
          onRefresh={() => onRefresh('options_chain')}
          refreshing={refreshTool.isPending && refreshTool.variables?.tool === 'options_chain'}
        >
          <OptionsSection
            options={data.tools.options_chain}
            pcr={data.tools.put_call_ratio}
            delivery={data.tools.delivery_percentage}
            vix={data.tools.india_vix}
            onRefresh={onRefresh}
            pending={refreshTool.isPending}
            pendingTool={refreshTool.variables?.tool ?? null}
          />
        </Section>

        <Section
          id="calendar"
          title="Corporate Actions"
          hint={data.refresh_hints.corporate_actions}
          onRefresh={() => onRefresh('corporate_actions')}
          refreshing={refreshTool.isPending && refreshTool.variables?.tool === 'corporate_actions'}
        >
          <CorporateActionsCard entry={data.tools.corporate_actions} symbol={symbol} />
        </Section>

        <Section id="risk" title="Risk">
          <div className="grid md:grid-cols-2 gap-4">
            <ToolCard
              title="Correlation"
              entry={data.tools.correlation_check}
              onRefresh={() => onRefresh('correlation_check')}
              refreshing={refreshTool.isPending && refreshTool.variables?.tool === 'correlation_check'}
            />
            <ToolCard
              title="Position Heat"
              entry={data.tools.position_heat}
              onRefresh={() => onRefresh('position_heat')}
              refreshing={refreshTool.isPending && refreshTool.variables?.tool === 'position_heat'}
            />
          </div>
        </Section>

        <Section
          id="vision"
          title="Chart Vision"
          hint={data.refresh_hints.chart_vision}
          onRefresh={() => onRefresh('chart_vision')}
          refreshing={refreshTool.isPending && refreshTool.variables?.tool === 'chart_vision'}
          expensive
        >
          <ToolPayload entry={data.tools.chart_vision} />
        </Section>

        <Section
          id="research"
          title="Web Research"
          hint={data.refresh_hints.web_search}
          onRefresh={() => onRefresh('web_search')}
          refreshing={refreshTool.isPending && refreshTool.variables?.tool === 'web_search'}
          expensive
        >
          <ToolPayload entry={data.tools.web_search} />
        </Section>

        <Section
          id="backtest"
          title="Quick Backtest"
          hint={data.refresh_hints.quick_backtest}
          onRefresh={() => onRefresh('quick_backtest')}
          refreshing={refreshTool.isPending && refreshTool.variables?.tool === 'quick_backtest'}
        >
          <ToolPayload entry={data.tools.quick_backtest} />
        </Section>

        <Section id="debate" title="Latest Debate">
          <LatestDebateCard debate={data.latest_debate} />
        </Section>
      </div>

      <ConfirmDialog
        open={confirmTool !== null}
        title="Re-run expensive tool"
        message={`Running ${confirmTool ?? ''} will call an external service and may incur cost. Continue?`}
        confirmLabel="Re-run"
        onConfirm={() => {
          if (confirmTool) onRefresh(confirmTool, true);
          setConfirmTool(null);
        }}
        onCancel={() => setConfirmTool(null)}
      />
    </div>
  );
}

function Header({ data }: { data: StockDetail }) {
  const snapshot = data.signal.snapshots[0] ?? null;
  const technical = snapshot?.technical as Record<string, unknown> | null;
  const sentiment = snapshot?.sentiment as Record<string, unknown> | null;
  const fundamentals = snapshot?.fundamentals as Record<string, unknown> | null;
  const techScore = toNumber(technical?.score);
  const sentScore = toNumber(sentiment?.score);
  const sector = typeof fundamentals?.sector === 'string' ? fundamentals.sector : null;
  const position = data.position;

  return (
    <div className="flex flex-wrap items-start gap-4 border-b border-border pb-4">
      <div className="flex-1 min-w-0">
        <div className="flex items-center gap-3 flex-wrap">
          <h1 className="text-2xl font-semibold text-white">{data.symbol}</h1>
          <LivePriceCell quote={data.quote} fallbackPrice={toNumber(fundamentals?.last_price)} />
          {snapshot?.trigger_state && <StatusBadge status={String(snapshot.trigger_state)} />}
          {sector && <span className="text-xs text-muted">{sector}</span>}
        </div>
        <div className="mt-2 flex flex-wrap gap-4 text-xs">
          <Score label="Technical" value={techScore} />
          <Score label="Sentiment" value={sentScore} />
          {position && (
            <span className="text-muted">
              Position: <span className="text-white font-mono">{position.quantity}</span>
              {position.last_price != null && (
                <> @ <span className="text-white font-mono">{position.last_price.toFixed(2)}</span></>
              )}
            </span>
          )}
        </div>
      </div>
      <div className="text-xs text-muted space-y-1">
        <div>Fetched {new Date(data.fetched_at).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata' })}</div>
        {data.quote && (
          <div>
            Source: <span className="text-white/80">{data.quote.source}</span>
          </div>
        )}
      </div>
    </div>
  );
}

function Score({ label, value }: { label: string; value: number | null }) {
  if (value == null) {
    return <span className="text-muted">{label}: -</span>;
  }
  const color = value > 0.2 ? 'text-success' : value < -0.2 ? 'text-danger' : 'text-warning';
  return (
    <span className="text-muted">
      {label}: <span className={`font-mono ${color}`}>{value.toFixed(2)}</span>
    </span>
  );
}

type SectionProps = {
  id: string;
  title: string;
  hint?: string;
  onRefresh?: () => void;
  refreshing?: boolean;
  expensive?: boolean;
  children: React.ReactNode;
};

function Section({ id, title, hint, onRefresh, refreshing, expensive, children }: SectionProps) {
  return (
    <section id={id} className="bg-surface-light rounded-lg border border-border p-4 scroll-mt-4">
      <div className="flex items-center justify-between mb-3 gap-3">
        <h2 className="text-sm font-semibold text-white flex items-center gap-2">
          {title}
          {hint && <HintBadge hint={hint} />}
        </h2>
        {onRefresh && (
          <button
            onClick={onRefresh}
            disabled={refreshing}
            className={`text-xs px-2 py-1 rounded border disabled:opacity-40 ${
              expensive
                ? 'border-warning/40 text-warning hover:bg-warning/10'
                : 'border-border text-muted hover:text-white hover:bg-surface-lighter'
            }`}
          >
            {refreshing ? 'Refreshing...' : expensive ? 'Re-run (expensive)' : 'Refresh'}
          </button>
        )}
      </div>
      {children}
    </section>
  );
}

function HintBadge({ hint }: { hint: string }) {
  const color =
    hint === 'fresh'
      ? 'bg-success/20 text-success'
      : hint === 'stale'
      ? 'bg-warning/20 text-warning'
      : hint === 'missing'
      ? 'bg-danger/20 text-danger'
      : 'bg-surface-lighter text-muted';
  return <span className={`text-[10px] uppercase tracking-wider px-1.5 py-0.5 rounded ${color}`}>{hint}</span>;
}

function OverviewCard({
  data,
  onRefresh,
  pending,
}: {
  data: StockDetail;
  onRefresh: (tool: string) => void;
  pending: boolean;
}) {
  const fundamentals = (data.signal.snapshots[0]?.fundamentals ?? null) as Record<string, unknown> | null;
  const fundamentalsEntry = data.tools.fundamentals;
  return (
    <div className="grid md:grid-cols-4 gap-3 text-sm">
      <Kpi label="Market Cap" value={formatNumber(fundamentals?.market_cap)} />
      <Kpi label="Day High" value={formatNumber(fundamentals?.day_high)} />
      <Kpi label="Day Low" value={formatNumber(fundamentals?.day_low)} />
      <Kpi label="Day %" value={formatPercent(fundamentals?.day_change_pct)} />
      <div className="md:col-span-4 flex items-center justify-between">
        <span className="text-xs text-muted">
          Fundamentals cached {fundamentalsEntry?.cached_at ? new Date(fundamentalsEntry.cached_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' }) : 'never'}
        </span>
        <button
          onClick={() => onRefresh('fundamentals')}
          disabled={pending}
          className="text-xs text-muted hover:text-white disabled:opacity-40"
        >
          Refresh fundamentals
        </button>
      </div>
    </div>
  );
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <div className="bg-surface rounded border border-border/40 p-3">
      <div className="text-[10px] uppercase tracking-wider text-muted">{label}</div>
      <div className="text-white font-mono mt-1">{value}</div>
    </div>
  );
}

function PriceChart({ candles }: { candles: Candle[] }) {
  const chartData = useMemo(
    () =>
      candles.map((c) => ({
        t: c.t.slice(0, 10),
        close: c.c,
        volume: c.v,
      })),
    [candles],
  );
  if (chartData.length === 0) {
    return <p className="text-muted text-xs">No candle data.</p>;
  }
  return (
    <div className="h-64">
      <ResponsiveContainer width="100%" height="100%">
        <ComposedChart data={chartData}>
          <CartesianGrid strokeDasharray="3 3" stroke="#2a2a2e" />
          <XAxis dataKey="t" tick={{ fontSize: 10, fill: '#888' }} />
          <YAxis yAxisId="price" tick={{ fontSize: 10, fill: '#888' }} domain={['auto', 'auto']} />
          <YAxis yAxisId="volume" orientation="right" tick={{ fontSize: 10, fill: '#555' }} />
          <Tooltip
            contentStyle={{ backgroundColor: '#1a1a1e', border: '1px solid #333', fontSize: 12 }}
            labelStyle={{ color: '#ccc' }}
          />
          <Bar yAxisId="volume" dataKey="volume" fill="#3f3f46" opacity={0.6} />
          <Line yAxisId="price" type="monotone" dataKey="close" stroke="#60a5fa" dot={false} strokeWidth={1.5} />
        </ComposedChart>
      </ResponsiveContainer>
    </div>
  );
}

function KeyValueCard({ payload }: { payload: Record<string, unknown> | null }) {
  if (!payload) return <p className="text-muted text-xs">No data.</p>;
  const entries = Object.entries(payload);
  return (
    <div className="grid md:grid-cols-2 gap-x-6 gap-y-1.5 text-xs">
      {entries.map(([k, v]) => (
        <div key={k} className="flex justify-between border-b border-border/30 py-1">
          <span className="text-muted">{k}</span>
          <span className="text-white font-mono">
            {typeof v === 'number' ? v.toFixed(4) : v == null ? '-' : String(v)}
          </span>
        </div>
      ))}
    </div>
  );
}

function SentimentCard({ data }: { data: StockDetail }) {
  const sentimentPayload = (data.signal.snapshots[0]?.sentiment ?? null) as Record<string, unknown> | null;
  const news = data.news ?? [];
  return (
    <div className="space-y-4">
      {sentimentPayload && <KeyValueCard payload={sentimentPayload} />}
      <div className="space-y-2">
        <h3 className="text-xs font-semibold text-muted uppercase tracking-wider">Recent news ({news.length})</h3>
        {news.length === 0 && <p className="text-muted text-xs">No news for this symbol.</p>}
        {news.slice(0, 10).map((item, i) => {
          const headline = (item.headline ?? {}) as Record<string, unknown>;
          const brief = (item.brief ?? null) as Record<string, unknown> | null;
          return (
            <div key={i} className="bg-surface rounded border border-border/40 p-3 text-xs">
              <div className="flex items-center gap-2 text-muted">
                <StatusBadge status={item.status} />
                {typeof headline.source === 'string' && <span>{headline.source}</span>}
                {typeof headline.fetched_at === 'string' && (
                  <span>{new Date(headline.fetched_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })}</span>
                )}
              </div>
              <div className="text-white mt-1">{String(headline.title ?? '-')}</div>
              {brief && typeof brief.summary === 'string' && (
                <div className="text-muted mt-1">{brief.summary}</div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}

function OptionsSection({
  options,
  pcr,
  delivery,
  vix,
  onRefresh,
  pending,
  pendingTool,
}: {
  options: ToolCacheEntry;
  pcr: ToolCacheEntry;
  delivery: ToolCacheEntry;
  vix: ToolCacheEntry;
  onRefresh: (tool: string) => void;
  pending: boolean;
  pendingTool: string | null;
}) {
  const opt = options.payload as Record<string, unknown> | null;
  const pcrValue = toNumber((pcr.payload as Record<string, unknown> | null)?.put_call_ratio);
  const deliveryValue = toNumber((delivery.payload as Record<string, unknown> | null)?.delivery_percentage);
  const vixValue = toNumber((vix.payload as Record<string, unknown> | null)?.vix);
  return (
    <div className="space-y-4">
      <div className="grid md:grid-cols-4 gap-3 text-sm">
        <Kpi label="Underlying" value={formatNumber(opt?.underlying_value)} />
        <Kpi label="PCR" value={pcrValue != null ? pcrValue.toFixed(3) : '-'} />
        <Kpi label="Delivery %" value={deliveryValue != null ? `${deliveryValue.toFixed(2)}%` : '-'} />
        <Kpi label="India VIX" value={vixValue != null ? vixValue.toFixed(2) : '-'} />
      </div>
      <div className="flex gap-2 text-xs">
        <button
          className="text-muted hover:text-white disabled:opacity-40"
          onClick={() => onRefresh('delivery_percentage')}
          disabled={pending}
        >
          {pending && pendingTool === 'delivery_percentage' ? 'Refreshing delivery...' : 'Refresh delivery'}
        </button>
        <span className="text-muted">|</span>
        <button
          className="text-muted hover:text-white disabled:opacity-40"
          onClick={() => onRefresh('india_vix')}
          disabled={pending}
        >
          {pending && pendingTool === 'india_vix' ? 'Refreshing VIX...' : 'Refresh VIX'}
        </button>
      </div>
      <details className="text-xs">
        <summary className="cursor-pointer text-muted hover:text-white">Raw options chain</summary>
        <pre className="mt-2 bg-surface rounded p-2 overflow-x-auto max-h-80 text-[11px]">
          {JSON.stringify(opt ?? null, null, 2)}
        </pre>
      </details>
    </div>
  );
}

function ToolCard({
  title,
  entry,
  onRefresh,
  refreshing,
}: {
  title: string;
  entry: ToolCacheEntry;
  onRefresh: () => void;
  refreshing: boolean;
}) {
  return (
    <div className="bg-surface rounded border border-border/40 p-3">
      <div className="flex items-center justify-between mb-2">
        <h3 className="text-xs font-semibold text-white">{title}</h3>
        <div className="flex items-center gap-2">
          <HintBadge hint={entry.stale ? 'stale' : entry.payload ? 'fresh' : 'missing'} />
          <button
            onClick={onRefresh}
            disabled={refreshing}
            className="text-[10px] text-muted hover:text-white disabled:opacity-40"
          >
            {refreshing ? '...' : 'refresh'}
          </button>
        </div>
      </div>
      <ToolPayload entry={entry} compact />
    </div>
  );
}

function ToolPayload({ entry, compact }: { entry: ToolCacheEntry; compact?: boolean }) {
  if (!entry.payload) {
    return <p className="text-muted text-xs">No cached data.</p>;
  }
  if (typeof entry.payload === 'object' && !Array.isArray(entry.payload)) {
    const obj = entry.payload as Record<string, unknown>;
    const simple = Object.fromEntries(
      Object.entries(obj).filter(([, v]) => typeof v !== 'object' || v === null),
    );
    if (compact && Object.keys(simple).length > 0) {
      return <KeyValueCard payload={simple} />;
    }
  }
  return (
    <details className="text-xs">
      <summary className="cursor-pointer text-muted hover:text-white">Show payload</summary>
      <pre className="mt-2 bg-surface rounded p-2 overflow-x-auto max-h-80 text-[11px]">
        {JSON.stringify(entry.payload, null, 2)}
      </pre>
    </details>
  );
}

type CorporateActionRow = {
  symbol?: string;
  Symbol?: string;
  series?: string;
  Series?: string;
  ind?: string;
  Industry?: string;
  subject?: string;
  Subject?: string;
  purpose?: string;
  Purpose?: string;
  exDate?: string;
  ExDate?: string;
  'Ex Date'?: string;
  recDate?: string;
  RecordDate?: string;
  'Record Date'?: string;
  bcStartDate?: string;
  bcEndDate?: string;
  caBroadcastDate?: string;
  faceVal?: string | number;
  FaceVal?: string | number;
  [key: string]: unknown;
};

function pickField<T = string>(row: CorporateActionRow, keys: string[]): T | null {
  for (const k of keys) {
    const v = row[k];
    if (v != null && v !== '' && v !== '-') return v as T;
  }
  return null;
}

function parseCaDate(value: string | null): Date | null {
  if (!value) return null;
  const m = value.match(/^(\d{1,2})-([A-Za-z]{3})-(\d{4})$/);
  if (m) {
    const d = new Date(`${m[1]} ${m[2]} ${m[3]} UTC`);
    return Number.isNaN(d.getTime()) ? null : d;
  }
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d;
}

function CorporateActionsCard({ entry, symbol }: { entry: ToolCacheEntry; symbol: string }) {
  const payload = entry.payload;
  let rows: CorporateActionRow[] = [];
  if (Array.isArray(payload)) {
    rows = payload as CorporateActionRow[];
  } else if (payload && typeof payload === 'object') {
    const maybeRecords = (payload as Record<string, unknown>).records;
    if (Array.isArray(maybeRecords)) rows = maybeRecords as CorporateActionRow[];
  } else if (typeof payload === 'string') {
    return (
      <p className="text-muted text-xs">
        Cached payload is in legacy format. Click <span className="text-white">Refresh</span> above to re-fetch.
      </p>
    );
  }

  if (rows.length === 0) {
    return <p className="text-muted text-xs">No cached corporate actions.</p>;
  }

  const normalized = rows.map((row) => {
    const rowSymbol = pickField<string>(row, ['symbol', 'Symbol']) ?? '';
    const subject = pickField<string>(row, ['subject', 'Subject', 'purpose', 'Purpose']) ?? '-';
    const exDateRaw = pickField<string>(row, ['exDate', 'ExDate', 'Ex Date', 'ex_date']);
    const recDateRaw = pickField<string>(row, ['recDate', 'RecordDate', 'Record Date', 'rec_date']);
    const series = pickField<string>(row, ['series', 'Series']);
    const faceVal = pickField<string | number>(row, ['faceVal', 'FaceVal', 'face_val']);
    return {
      symbol: rowSymbol.toUpperCase(),
      series,
      subject,
      exDate: exDateRaw,
      exDateParsed: parseCaDate(exDateRaw),
      recDate: recDateRaw,
      faceVal,
    };
  });

  const symbolUpper = symbol.toUpperCase();
  const forSymbol = normalized.filter((r) => r.symbol === symbolUpper);
  const display = forSymbol.length > 0 ? forSymbol : normalized;
  const sorted = [...display].sort((a, b) => {
    const at = a.exDateParsed?.getTime() ?? 0;
    const bt = b.exDateParsed?.getTime() ?? 0;
    return at - bt;
  });

  return (
    <div className="space-y-2">
      {forSymbol.length === 0 && (
        <p className="text-[11px] text-muted">
          No actions for <span className="text-white">{symbolUpper}</span> in the current feed. Showing all {normalized.length}.
        </p>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="text-[10px] uppercase tracking-wider text-muted border-b border-border/40">
              <th className="text-left font-normal py-1.5 pr-3">Ex Date</th>
              <th className="text-left font-normal py-1.5 pr-3">Symbol</th>
              <th className="text-left font-normal py-1.5 pr-3">Purpose</th>
              <th className="text-left font-normal py-1.5 pr-3">Record Date</th>
              <th className="text-left font-normal py-1.5 pr-3">Series</th>
              <th className="text-right font-normal py-1.5">Face Val</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map((r, i) => (
              <tr key={i} className="border-b border-border/20">
                <td className="py-1.5 pr-3 font-mono text-white/90 whitespace-nowrap">{r.exDate ?? '-'}</td>
                <td className="py-1.5 pr-3 text-white/90">{r.symbol}</td>
                <td className="py-1.5 pr-3 text-white/80">{r.subject}</td>
                <td className="py-1.5 pr-3 font-mono text-muted whitespace-nowrap">{r.recDate ?? '-'}</td>
                <td className="py-1.5 pr-3 text-muted">{r.series ?? '-'}</td>
                <td className="py-1.5 text-right font-mono text-muted">{r.faceVal != null ? String(r.faceVal) : '-'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function LatestDebateCard({ debate }: { debate: StockDetail['latest_debate'] }) {
  if (!debate) {
    return <p className="text-muted text-xs">No debate has run for this symbol.</p>;
  }
  const decision = (debate.decision ?? {}) as Record<string, unknown>;
  return (
    <div className="space-y-2 text-xs">
      <div className="flex items-center gap-3">
        {typeof decision.action === 'string' && <StatusBadge status={decision.action} />}
        <span className="text-muted">
          {new Date(debate.created_at).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })}
        </span>
        <Link to={`/debates/${debate.id}`} className="text-accent-light hover:underline ml-auto">
          Open debate →
        </Link>
      </div>
      {debate.reasoning && <p className="text-white/80">{debate.reasoning}</p>}
      <p className="text-muted">
        {Array.isArray(debate.tool_calls) ? debate.tool_calls.length : 0} tool call(s) recorded
      </p>
    </div>
  );
}

function toNumber(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) return value;
  if (typeof value === 'string') {
    const n = parseFloat(value);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

function formatNumber(value: unknown): string {
  const n = toNumber(value);
  if (n == null) return '-';
  if (Math.abs(n) >= 1e9) return `${(n / 1e9).toFixed(2)}B`;
  if (Math.abs(n) >= 1e7) return `${(n / 1e7).toFixed(2)}Cr`;
  if (Math.abs(n) >= 1e5) return `${(n / 1e5).toFixed(2)}L`;
  return n.toFixed(2);
}

function formatPercent(value: unknown): string {
  const n = toNumber(value);
  if (n == null) return '-';
  return `${n > 0 ? '+' : ''}${n.toFixed(2)}%`;
}
