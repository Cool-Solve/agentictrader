import { useMemo, useState } from 'react';
import type { DebateDetail } from '../../../types';
import { JsonBlock } from '../primitives';
import { formatIST } from '../format';

const STAGE_LABELS: Record<string, string> = {
  analyst_bull: 'Bull Analyst',
  analyst_bear: 'Bear Analyst',
  researcher: 'Researcher',
  risk_manager: 'Risk Manager',
  portfolio_manager: 'Portfolio Manager',
};

type FilterMode = 'all' | 'errors' | 'cached' | 'uncached';

function coerceString(v: unknown): string | undefined {
  return typeof v === 'string' && v ? v : undefined;
}

interface ToolRow {
  index: number;
  name: string;
  stage: string | null;
  duration: number | null;
  cacheHit: boolean;
  error: string | null;
  calledAt: string | null;
  raw: Record<string, unknown>;
}

export default function ToolsTab({
  detail,
  initialFilter,
  initialStage,
  initialSearch,
  onFilterChange,
}: {
  detail: DebateDetail;
  initialFilter: FilterMode;
  initialStage: string;
  initialSearch: string;
  onFilterChange: (next: { filter: FilterMode; stage: string; search: string }) => void;
}) {
  const [filter, setFilter] = useState<FilterMode>(initialFilter);
  const [stage, setStage] = useState<string>(initialStage);
  const [search, setSearch] = useState<string>(initialSearch);

  const updateFilter = (f: FilterMode) => {
    setFilter(f);
    onFilterChange({ filter: f, stage, search });
  };
  const updateStage = (s: string) => {
    setStage(s);
    onFilterChange({ filter, stage: s, search });
  };
  const updateSearch = (s: string) => {
    setSearch(s);
    onFilterChange({ filter, stage, search: s });
  };

  const rows: ToolRow[] = useMemo(() => {
    const transcript = Array.isArray(detail.payload.transcript) ? detail.payload.transcript : [];
    const stageByName = new Map<string, string>();
    for (const t of transcript) {
      for (const n of t.tool_names ?? []) stageByName.set(n, t.node);
    }
    const calls = Array.isArray(detail.tool_calls) ? detail.tool_calls : [];
    return calls.map((tc, i) => {
      const rec = tc as Record<string, unknown>;
      const name = coerceString(rec.name) ?? 'unknown';
      return {
        index: i,
        name,
        stage: stageByName.get(name) ?? null,
        duration: typeof rec.duration_ms === 'number' ? rec.duration_ms : null,
        cacheHit: Boolean(rec.cache_hit),
        error: coerceString(rec.error) ?? null,
        calledAt: coerceString(rec.called_at) ?? coerceString(rec.completed_at) ?? null,
        raw: rec,
      };
    });
  }, [detail]);

  const stages = useMemo(() => {
    const s = new Set<string>();
    rows.forEach((r) => r.stage && s.add(r.stage));
    return Array.from(s);
  }, [rows]);

  const filteredRows = useMemo(() => {
    return rows.filter((r) => {
      if (filter === 'errors' && !r.error) return false;
      if (filter === 'cached' && !r.cacheHit) return false;
      if (filter === 'uncached' && r.cacheHit) return false;
      if (stage && r.stage !== stage) return false;
      if (search && !r.name.toLowerCase().includes(search.toLowerCase())) return false;
      return true;
    });
  }, [rows, filter, stage, search]);

  const counts = useMemo(
    () => ({
      all: rows.length,
      errors: rows.filter((r) => r.error).length,
      cached: rows.filter((r) => r.cacheHit).length,
      uncached: rows.filter((r) => !r.cacheHit).length,
    }),
    [rows],
  );

  const grouped = useMemo(() => {
    const m = new Map<string, ToolRow[]>();
    for (const r of filteredRows) {
      const key = r.stage ?? '_unknown';
      const arr = m.get(key) ?? [];
      arr.push(r);
      m.set(key, arr);
    }
    return m;
  }, [filteredRows]);

  const chipCls = (active: boolean, tone: 'default' | 'danger' | 'success' = 'default') => {
    if (active) {
      if (tone === 'danger') return 'bg-danger/20 text-danger';
      if (tone === 'success') return 'bg-success/20 text-success';
      return 'bg-accent/20 text-accent-light';
    }
    return 'bg-surface-lighter text-muted hover:bg-surface';
  };

  const renderRow = (r: ToolRow) => {
    const input = r.raw.args ?? r.raw.input ?? r.raw.params ?? null;
    const output = r.raw.result ?? r.raw.output ?? null;
    const provider = coerceString(r.raw.provider);
    return (
      <details key={r.index} className="bg-surface rounded border border-border">
        <summary className="cursor-pointer px-3 py-2 flex flex-wrap items-center gap-2 text-xs hover:bg-surface-light">
          <span className="font-mono text-accent-light">{r.name}</span>
          {r.stage && (
            <span className="text-[10px] text-muted">
              {STAGE_LABELS[r.stage] ?? r.stage}
            </span>
          )}
          {r.duration != null && (
            <span className="text-[10px] text-muted">{r.duration.toFixed(0)}ms</span>
          )}
          {r.cacheHit && (
            <span className="text-[10px] text-success bg-success/10 rounded px-1.5 py-0.5">cached</span>
          )}
          {r.error && (
            <span className="text-[10px] text-danger bg-danger/10 rounded px-1.5 py-0.5">error</span>
          )}
          {provider && <span className="text-[10px] text-muted">{provider}</span>}
          {r.calledAt && (
            <span className="ml-auto text-[10px] text-muted">{formatIST(r.calledAt)}</span>
          )}
        </summary>
        <div className="px-3 pb-3 space-y-2">
          {r.error && (
            <div className="rounded border border-danger/40 bg-danger/5 p-2 text-[11px] text-danger">
              {r.error}
            </div>
          )}
          {input != null && (
            <div>
              <p className="text-[10px] uppercase tracking-[0.18em] text-muted mb-1">Input</p>
              <JsonBlock value={input} maxHeight="12rem" />
            </div>
          )}
          {output != null && (
            <div>
              <p className="text-[10px] uppercase tracking-[0.18em] text-muted mb-1">Output</p>
              <JsonBlock value={output} maxHeight="16rem" />
            </div>
          )}
          <details className="text-[11px]">
            <summary className="cursor-pointer text-muted hover:text-white">Raw payload</summary>
            <JsonBlock value={r.raw} />
          </details>
        </div>
      </details>
    );
  };

  return (
    <div className="space-y-3">
      <div className="bg-surface-light rounded-lg border border-border p-3 flex flex-wrap items-center gap-2">
        <span className="text-xs text-muted">{rows.length} tool calls</span>
        <div className="flex flex-wrap gap-1 ml-2">
          <button
            type="button"
            onClick={() => updateFilter('all')}
            className={`rounded px-2 py-0.5 text-[11px] font-medium ${chipCls(filter === 'all')}`}
          >
            All <span className="font-mono opacity-80">{counts.all}</span>
          </button>
          <button
            type="button"
            onClick={() => updateFilter('errors')}
            className={`rounded px-2 py-0.5 text-[11px] font-medium ${chipCls(filter === 'errors', 'danger')}`}
          >
            Errors <span className="font-mono opacity-80">{counts.errors}</span>
          </button>
          <button
            type="button"
            onClick={() => updateFilter('cached')}
            className={`rounded px-2 py-0.5 text-[11px] font-medium ${chipCls(filter === 'cached', 'success')}`}
          >
            Cached <span className="font-mono opacity-80">{counts.cached}</span>
          </button>
          <button
            type="button"
            onClick={() => updateFilter('uncached')}
            className={`rounded px-2 py-0.5 text-[11px] font-medium ${chipCls(filter === 'uncached')}`}
          >
            Uncached <span className="font-mono opacity-80">{counts.uncached}</span>
          </button>
        </div>
        <select
          value={stage}
          onChange={(e) => updateStage(e.target.value)}
          className="bg-surface border border-border rounded px-2 py-1 text-[11px] text-white"
        >
          <option value="">All stages</option>
          {stages.map((s) => (
            <option key={s} value={s}>
              {STAGE_LABELS[s] ?? s}
            </option>
          ))}
        </select>
        <input
          type="text"
          value={search}
          onChange={(e) => updateSearch(e.target.value)}
          placeholder="Search tool name…"
          className="bg-surface border border-border rounded px-2 py-1 text-[11px] text-white flex-1 min-w-[10rem]"
        />
      </div>

      {rows.length === 0 ? (
        <p className="text-xs text-muted italic">No tool calls recorded.</p>
      ) : filteredRows.length === 0 ? (
        <p className="text-xs text-muted italic">No tool calls match current filters.</p>
      ) : stage === '' && filter === 'all' ? (
        <div className="space-y-3">
          {Array.from(grouped.entries()).map(([stageKey, list]) => (
            <div key={stageKey} className="space-y-1.5">
              <p className="text-[11px] uppercase tracking-[0.18em] text-muted">
                {stageKey === '_unknown' ? 'Unassigned' : STAGE_LABELS[stageKey] ?? stageKey}
                <span className="ml-1.5 font-mono">({list.length})</span>
              </p>
              <div className="space-y-1.5">{list.map(renderRow)}</div>
            </div>
          ))}
        </div>
      ) : (
        <div className="space-y-1.5">{filteredRows.map(renderRow)}</div>
      )}
    </div>
  );
}
