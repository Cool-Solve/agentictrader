import { useMemo, useState } from 'react';
import type { SystemEvent } from '../../../types';
import { JsonBlock } from '../primitives';
import { formatIST, formatRelativeIST } from '../format';

type Filter = 'all' | 'errors' | 'warnings' | 'trades' | 'risk';

function coerceString(v: unknown): string | undefined {
  return typeof v === 'string' && v ? v : undefined;
}

function levelDot(level: string): string {
  const l = level.toLowerCase();
  if (l === 'error') return 'bg-danger';
  if (l === 'warning') return 'bg-warning';
  return 'bg-accent-light';
}

function levelChip(level: string): string {
  const l = level.toLowerCase();
  if (l === 'error') return 'bg-danger/15 text-danger';
  if (l === 'warning') return 'bg-warning/15 text-warning';
  return 'bg-accent/15 text-accent-light';
}

function summarize(ev: SystemEvent): string {
  const p = (ev.payload ?? {}) as Record<string, unknown>;
  const msg =
    coerceString(p.message) ??
    coerceString(p.reason) ??
    coerceString(p.error) ??
    coerceString(p.summary);
  if (msg) return msg;
  const side = coerceString(p.side);
  const qty = typeof p.quantity === 'number' ? p.quantity : null;
  const price = typeof p.price === 'number' ? p.price : null;
  if (side && qty != null && price != null) return `${side} ${qty} @ ${price}`;
  const action = coerceString(p.action);
  if (action) return action;
  return '';
}

const TRADE_TYPES = new Set(['order_submitted', 'fill', 'trade', 'order_filled', 'order_cancelled']);
const RISK_TYPES = new Set(['risk_veto', 'alert', 'risk_check']);

export default function EventsTab({
  events,
  isLoading,
}: {
  events: SystemEvent[] | undefined;
  isLoading: boolean;
}) {
  const [filter, setFilter] = useState<Filter>('all');

  const counts = useMemo(() => {
    const list = events ?? [];
    return {
      all: list.length,
      errors: list.filter((e) => e.level === 'error').length,
      warnings: list.filter((e) => e.level === 'warning').length,
      trades: list.filter((e) => TRADE_TYPES.has(e.event_type)).length,
      risk: list.filter((e) => RISK_TYPES.has(e.event_type)).length,
    };
  }, [events]);

  const filtered = useMemo(() => {
    const list = events ?? [];
    return list.filter((e) => {
      if (filter === 'all') return true;
      if (filter === 'errors') return e.level === 'error';
      if (filter === 'warnings') return e.level === 'warning';
      if (filter === 'trades') return TRADE_TYPES.has(e.event_type);
      if (filter === 'risk') return RISK_TYPES.has(e.event_type);
      return true;
    });
  }, [events, filter]);

  const chipCls = (active: boolean, tone: 'default' | 'danger' | 'warning' = 'default') => {
    if (active) {
      if (tone === 'danger') return 'bg-danger/20 text-danger';
      if (tone === 'warning') return 'bg-warning/20 text-warning';
      return 'bg-accent/20 text-accent-light';
    }
    return 'bg-surface-lighter text-muted hover:bg-surface';
  };

  if (isLoading && !events) {
    return <div className="animate-pulse bg-surface-light h-60 rounded-lg" />;
  }

  return (
    <div className="space-y-3">
      <div className="bg-surface-light rounded-lg border border-border p-3 flex flex-wrap items-center gap-2">
        <span className="text-xs text-muted">{counts.all} events</span>
        <div className="flex flex-wrap gap-1 ml-2">
          <button
            type="button"
            onClick={() => setFilter('all')}
            className={`rounded px-2 py-0.5 text-[11px] font-medium ${chipCls(filter === 'all')}`}
          >
            All <span className="font-mono opacity-80">{counts.all}</span>
          </button>
          <button
            type="button"
            onClick={() => setFilter('errors')}
            className={`rounded px-2 py-0.5 text-[11px] font-medium ${chipCls(filter === 'errors', 'danger')}`}
          >
            Errors <span className="font-mono opacity-80">{counts.errors}</span>
          </button>
          <button
            type="button"
            onClick={() => setFilter('warnings')}
            className={`rounded px-2 py-0.5 text-[11px] font-medium ${chipCls(filter === 'warnings', 'warning')}`}
          >
            Warnings <span className="font-mono opacity-80">{counts.warnings}</span>
          </button>
          <button
            type="button"
            onClick={() => setFilter('trades')}
            className={`rounded px-2 py-0.5 text-[11px] font-medium ${chipCls(filter === 'trades')}`}
          >
            Trades <span className="font-mono opacity-80">{counts.trades}</span>
          </button>
          <button
            type="button"
            onClick={() => setFilter('risk')}
            className={`rounded px-2 py-0.5 text-[11px] font-medium ${chipCls(filter === 'risk', 'warning')}`}
          >
            Risk <span className="font-mono opacity-80">{counts.risk}</span>
          </button>
        </div>
      </div>

      {filtered.length === 0 ? (
        <p className="text-xs text-muted italic">No events match.</p>
      ) : (
        <div className="bg-surface-light rounded-lg border border-border p-4">
          <ol className="space-y-3">
            {filtered.map((ev) => {
              const summary = summarize(ev);
              return (
                <li key={ev.id} className="flex gap-3">
                  <div className="flex flex-col items-center pt-1.5">
                    <span className={`w-2 h-2 rounded-full ${levelDot(ev.level)}`} />
                    <span className="w-px flex-1 bg-surface-lighter mt-1" />
                  </div>
                  <div className="flex-1 min-w-0">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-medium text-white">{ev.event_type}</span>
                      <span className={`text-[10px] px-1.5 py-0.5 rounded ${levelChip(ev.level)}`}>
                        {ev.level}
                      </span>
                      <span className="text-[10px] text-muted">{ev.source}</span>
                      {ev.symbol && (
                        <span className="text-[10px] font-mono text-muted">{ev.symbol}</span>
                      )}
                      <span
                        className="ml-auto text-[10px] text-muted"
                        title={formatIST(ev.created_at)}
                      >
                        {formatRelativeIST(ev.created_at)}
                      </span>
                    </div>
                    {summary && <p className="text-xs text-muted mt-0.5">{summary}</p>}
                    <details className="mt-1 text-[11px]">
                      <summary className="cursor-pointer text-muted hover:text-white">
                        Payload
                      </summary>
                      <JsonBlock value={ev.payload} maxHeight="14rem" />
                    </details>
                  </div>
                </li>
              );
            })}
          </ol>
        </div>
      )}
    </div>
  );
}
