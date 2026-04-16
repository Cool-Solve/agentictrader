import type { DebateDetail, LineageData } from '../../../types';
import StatusBadge from '../../StatusBadge';
import { ExpandableText, JsonBlock, SectionLabel } from '../primitives';
import { formatIST } from '../format';

function coerceString(v: unknown): string | undefined {
  return typeof v === 'string' && v ? v : undefined;
}

function coerceNumber(v: unknown): number | undefined {
  return typeof v === 'number' && !Number.isNaN(v) ? v : undefined;
}

function coerceRecord(v: unknown): Record<string, unknown> | null {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return null;
  return v as Record<string, unknown>;
}

function coerceStringArray(v: unknown): string[] {
  if (!Array.isArray(v)) return [];
  return v.filter((x): x is string => typeof x === 'string' && x.length > 0);
}

function MagnitudePips({ value }: { value: number }) {
  const clamped = Math.max(0, Math.min(5, Math.round(value)));
  return (
    <span className="inline-flex items-center gap-0.5">
      {Array.from({ length: 5 }).map((_, i) => (
        <span
          key={i}
          className={`h-2.5 w-2.5 rounded-sm ${i < clamped ? 'bg-accent' : 'bg-surface-lighter'}`}
        />
      ))}
      <span className="ml-1.5 text-[10px] font-mono text-muted">{clamped}/5</span>
    </span>
  );
}

function InputSnapshot({ payloadRec }: { payloadRec: Record<string, unknown> }) {
  const entries: Array<[string, unknown]> = (
    [
      ['technical', payloadRec.technical],
      ['sentiment', payloadRec.sentiment],
      ['fundamentals', payloadRec.fundamentals],
      ['fii_dii_today', payloadRec.fii_dii_today],
      ['global_cues', payloadRec.global_cues],
      ['positions', payloadRec.positions],
    ] as Array<[string, unknown]>
  ).filter(([, v]) => v != null);

  const vix = payloadRec.vix;
  const cash = payloadRec.cash;

  return (
    <div className="bg-surface-light rounded-lg border border-border p-4">
      <h3 className="text-sm font-medium text-white mb-3">Input snapshot</h3>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3 mb-3">
        {typeof vix === 'number' && (
          <div>
            <span className="text-[11px] uppercase tracking-[0.18em] text-muted">VIX</span>
            <p className="text-white font-mono">{vix.toFixed(2)}</p>
          </div>
        )}
        {typeof cash === 'number' && (
          <div>
            <span className="text-[11px] uppercase tracking-[0.18em] text-muted">Cash</span>
            <p className="text-white font-mono">
              ₹{cash.toLocaleString('en-IN', { maximumFractionDigits: 0 })}
            </p>
          </div>
        )}
        {Array.isArray(payloadRec.positions) && (
          <div>
            <span className="text-[11px] uppercase tracking-[0.18em] text-muted">Positions</span>
            <p className="text-white font-mono">{(payloadRec.positions as unknown[]).length}</p>
          </div>
        )}
      </div>
      <div className="space-y-2">
        {entries.map(([label, value]) => (
          <details key={label} className="text-xs">
            <summary className="cursor-pointer text-muted hover:text-white py-1">
              <span className="font-mono text-accent-light">{label}</span>
            </summary>
            <JsonBlock value={value} />
          </details>
        ))}
      </div>
    </div>
  );
}

export default function TriggerTab({
  detail,
  lineage,
}: {
  detail: DebateDetail;
  lineage: LineageData | undefined;
}) {
  const payloadRec = detail.payload as Record<string, unknown>;
  const triggerContext = coerceRecord(payloadRec.trigger_context) ?? {};
  const triggeredBy = coerceString(payloadRec.triggered_by) ?? 'unknown';
  const headlineId = coerceString(triggerContext.headline_id);
  const newsBrief = coerceRecord(triggerContext.news_brief);
  const triggerDetails = coerceRecord(triggerContext.details) ?? {};
  const triggerKind = coerceString(triggerContext.trigger_kind);
  const triggeredAt = coerceString(triggerContext.triggered_at);
  const requestId =
    coerceString(triggerContext.request_id) ?? coerceString(triggerDetails.request_id);
  const note = coerceString(triggerContext.note) ?? coerceString(triggerDetails.note);

  const lineageHeadline = lineage?.flow?.headline ?? null;
  const rawHeadline = coerceRecord(lineage?.raw_headline);

  // Title resolution: lineage flow.headline.title → raw_headline.title → null
  const headlineTitle =
    coerceString(lineageHeadline?.title) ??
    coerceString(rawHeadline?.title) ??
    null;
  const headlineSource =
    coerceString(lineageHeadline?.source) ?? coerceString(rawHeadline?.source) ?? null;
  const headlineFetched =
    coerceString(lineageHeadline?.fetched_at) ??
    coerceString(rawHeadline?.fetched_at) ??
    null;
  const headlineUrl = coerceString(rawHeadline?.url);
  const headlineBody = coerceString(rawHeadline?.body);
  const headlineTickers =
    (lineageHeadline?.tickers && lineageHeadline.tickers.length > 0
      ? lineageHeadline.tickers
      : coerceStringArray(rawHeadline?.tickers)) ?? [];
  const headlineDirection =
    coerceString(lineageHeadline?.direction) ?? coerceString(newsBrief?.direction);
  const headlineTimeSensitivity =
    coerceString(lineageHeadline?.time_sensitivity) ??
    coerceString(newsBrief?.time_sensitivity);

  // Brief fields (NewsBrief: tickers, industries, event_type, direction, magnitude, time_sensitivity, rationale, counter_considerations)
  const briefRationale = coerceString(newsBrief?.rationale);
  const briefCounter = coerceString(newsBrief?.counter_considerations);
  const briefEventType = coerceString(newsBrief?.event_type);
  const briefMagnitude = coerceNumber(newsBrief?.magnitude);
  const briefIndustries = coerceStringArray(newsBrief?.industries);
  const briefTickers = coerceStringArray(newsBrief?.tickers);

  const isNewsTrigger = triggeredBy === 'news' || Boolean(headlineId);

  return (
    <div className="space-y-4">
      {/* Source news hero — only shown for news triggers */}
      {isNewsTrigger && (
        <div className="bg-surface-light rounded-lg border border-border overflow-hidden">
          <div className="px-4 py-3 border-b border-border bg-surface flex flex-wrap items-center gap-2">
            <span className="text-[10px] uppercase tracking-[0.2em] text-accent-light font-semibold">
              Source news
            </span>
            {headlineSource && (
              <span className="rounded bg-surface-lighter px-1.5 py-0.5 text-[10px] font-medium text-muted">
                {headlineSource}
              </span>
            )}
            {headlineFetched && (
              <span className="text-[10px] text-muted">{formatIST(headlineFetched)}</span>
            )}
            {headlineUrl && (
              <a
                href={headlineUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="ml-auto text-[11px] text-accent-light hover:text-accent"
              >
                Open original ↗
              </a>
            )}
          </div>

          <div className="px-4 py-4">
            {headlineTitle ? (
              <h3 className="text-base font-semibold text-white leading-snug">{headlineTitle}</h3>
            ) : (
              <p className="text-sm text-muted italic">
                Headline title not yet loaded
                {headlineId && (
                  <>
                    {' '}
                    (id <span className="font-mono text-[11px]">{headlineId.slice(0, 16)}…</span>)
                  </>
                )}
              </p>
            )}

            {headlineBody && (
              <div className="mt-2">
                <ExpandableText text={headlineBody} threshold={400} />
              </div>
            )}

            {/* Brief signals row */}
            {(headlineDirection ||
              briefEventType ||
              briefMagnitude != null ||
              headlineTimeSensitivity ||
              (briefTickers.length === 0 && headlineTickers.length > 0)) && (
              <div className="mt-3 grid grid-cols-2 md:grid-cols-4 gap-3 text-xs">
                {headlineDirection && (
                  <div>
                    <p className="text-[10px] uppercase tracking-[0.18em] text-muted mb-1">
                      Direction
                    </p>
                    <StatusBadge status={headlineDirection} />
                  </div>
                )}
                {briefEventType && (
                  <div>
                    <p className="text-[10px] uppercase tracking-[0.18em] text-muted mb-1">
                      Event type
                    </p>
                    <span className="rounded bg-surface px-1.5 py-0.5 text-[11px] text-white capitalize">
                      {briefEventType}
                    </span>
                  </div>
                )}
                {briefMagnitude != null && (
                  <div>
                    <p className="text-[10px] uppercase tracking-[0.18em] text-muted mb-1">
                      Magnitude
                    </p>
                    <MagnitudePips value={briefMagnitude} />
                  </div>
                )}
                {headlineTimeSensitivity && (
                  <div>
                    <p className="text-[10px] uppercase tracking-[0.18em] text-muted mb-1">
                      Time sensitivity
                    </p>
                    <span className="rounded bg-surface px-1.5 py-0.5 text-[11px] text-white capitalize">
                      {headlineTimeSensitivity.replace('_', ' ')}
                    </span>
                  </div>
                )}
              </div>
            )}

            {/* Tickers + industries */}
            {(headlineTickers.length > 0 ||
              briefTickers.length > 0 ||
              briefIndustries.length > 0) && (
              <div className="mt-3 space-y-2">
                {(headlineTickers.length > 0 || briefTickers.length > 0) && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[10px] uppercase tracking-[0.18em] text-muted">
                      Tickers
                    </span>
                    {(headlineTickers.length > 0 ? headlineTickers : briefTickers).map((t) => (
                      <span
                        key={t}
                        className="rounded bg-accent/15 px-1.5 py-0.5 text-[10px] font-mono text-accent-light"
                      >
                        {t}
                      </span>
                    ))}
                  </div>
                )}
                {briefIndustries.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[10px] uppercase tracking-[0.18em] text-muted">
                      Industries
                    </span>
                    {briefIndustries.map((i) => (
                      <span
                        key={i}
                        className="rounded bg-surface px-1.5 py-0.5 text-[10px] text-muted"
                      >
                        {i}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Brief rationale + counter */}
            {(briefRationale || briefCounter) && (
              <div className="mt-4 grid grid-cols-1 md:grid-cols-2 gap-3">
                {briefRationale && (
                  <div className="rounded border border-border bg-surface/40 p-3">
                    <SectionLabel>Why it matters</SectionLabel>
                    <ExpandableText text={briefRationale} threshold={500} />
                  </div>
                )}
                {briefCounter && (
                  <div className="rounded border border-border bg-surface/40 p-3">
                    <SectionLabel>Counter considerations</SectionLabel>
                    <ExpandableText text={briefCounter} threshold={500} />
                  </div>
                )}
              </div>
            )}

            {/* Footer meta */}
            <div className="mt-4 pt-3 border-t border-border flex flex-wrap items-center gap-x-4 gap-y-1 text-[10px] text-muted">
              {headlineId && (
                <span className="font-mono">
                  headline {headlineId.slice(0, 12)}…{headlineId.slice(-4)}
                </span>
              )}
              {triggeredAt && <span>triggered {formatIST(triggeredAt)}</span>}
              {headlineId && (
                <a
                  href={`/lineage?headline_id=${encodeURIComponent(headlineId)}`}
                  className="ml-auto text-accent-light hover:text-accent"
                >
                  Open full lineage →
                </a>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Trigger metadata — for non-news triggers, or supplementary info */}
      {!isNewsTrigger && (
        <div className="bg-surface-light rounded-lg border border-border p-4">
          <div className="flex flex-wrap items-center gap-2 mb-3">
            <span className="text-[10px] uppercase tracking-[0.2em] text-muted font-semibold">
              Triggered by
            </span>
            <StatusBadge status={triggeredBy} label={triggeredBy} />
            {triggerKind && triggerKind !== triggeredBy && (
              <StatusBadge status={triggerKind} label={triggerKind} />
            )}
            {triggeredAt && (
              <span className="text-xs text-muted ml-auto">{formatIST(triggeredAt)}</span>
            )}
          </div>

          {triggeredBy === 'manual' && (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
              {requestId && (
                <div>
                  <p className="text-[10px] uppercase tracking-[0.18em] text-muted mb-0.5">
                    Request ID
                  </p>
                  <p className="font-mono text-white text-[11px] break-all">{requestId}</p>
                </div>
              )}
              <div>
                <p className="text-[10px] uppercase tracking-[0.18em] text-muted mb-0.5">Source</p>
                <p className="text-white">
                  {coerceString(triggerDetails.source) ?? 'dashboard_v2'}
                </p>
              </div>
              {note && (
                <div className="md:col-span-2">
                  <p className="text-[10px] uppercase tracking-[0.18em] text-muted mb-0.5">Note</p>
                  <p className="text-white">{note}</p>
                </div>
              )}
            </div>
          )}

          {triggeredBy !== 'manual' && Object.keys(triggerDetails).length > 0 && (
            <div className="space-y-1.5">
              <SectionLabel>Trigger details</SectionLabel>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
                {Object.entries(triggerDetails).map(([k, v]) => {
                  const isPrimitive =
                    typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean';
                  return (
                    <div key={k} className="flex items-baseline gap-2">
                      <span className="text-[10px] uppercase tracking-[0.15em] text-muted min-w-[6rem]">
                        {k}
                      </span>
                      {isPrimitive ? (
                        <span className="font-mono text-white text-[11px] break-all">
                          {String(v)}
                        </span>
                      ) : (
                        <details className="text-[11px]">
                          <summary className="cursor-pointer text-muted hover:text-white">
                            view
                          </summary>
                          <JsonBlock value={v} maxHeight="8rem" />
                        </details>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}

      {/* For news triggers: still show extra trigger details / raw_context behind a disclosure */}
      {isNewsTrigger && Object.keys(triggerDetails).length > 0 && (
        <div className="bg-surface-light rounded-lg border border-border p-4">
          <SectionLabel>Trigger details</SectionLabel>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-x-4 gap-y-1.5 text-xs">
            {Object.entries(triggerDetails).map(([k, v]) => {
              const isPrimitive =
                typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean';
              return (
                <div key={k} className="flex items-baseline gap-2">
                  <span className="text-[10px] uppercase tracking-[0.15em] text-muted min-w-[6rem]">
                    {k}
                  </span>
                  {isPrimitive ? (
                    <span className="font-mono text-white text-[11px] break-all">{String(v)}</span>
                  ) : (
                    <details className="text-[11px]">
                      <summary className="cursor-pointer text-muted hover:text-white">view</summary>
                      <JsonBlock value={v} maxHeight="8rem" />
                    </details>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      <details className="text-[11px] text-muted">
        <summary className="cursor-pointer hover:text-white">Raw trigger_context</summary>
        <JsonBlock value={triggerContext} />
      </details>

      <InputSnapshot payloadRec={payloadRec} />
    </div>
  );
}
