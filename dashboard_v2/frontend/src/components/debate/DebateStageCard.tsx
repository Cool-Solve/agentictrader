import type {
  AnalystCaseView,
  DebatePayloadView,
  DebateTurnView,
  ResearchSummaryView,
  RiskVerdictView,
  TradeDecisionView,
} from '../../types';
import StatusBadge from '../StatusBadge';
import { ConfidenceBar, ExpandableText, PillRow, SectionLabel } from './primitives';
import { formatPct, parseMessage } from './format';

function AnalystCard({
  thesis,
  turn,
}: {
  thesis: string | null | undefined;
  turn: DebateTurnView | undefined;
}) {
  const parsed = parseMessage<AnalystCaseView>(turn?.message);
  const bodyText = thesis || parsed?.thesis || turn?.message || '';
  const confidence = typeof parsed?.confidence === 'number' ? parsed.confidence : null;
  const keyPoints = Array.isArray(parsed?.key_points) ? parsed.key_points : [];
  return (
    <div className="space-y-3">
      {bodyText && <ExpandableText text={bodyText} />}
      {confidence != null && (
        <div>
          <SectionLabel>Confidence</SectionLabel>
          <ConfidenceBar value={confidence} />
        </div>
      )}
      {keyPoints.length > 0 && (
        <div>
          <SectionLabel>Key points</SectionLabel>
          <ul className="list-disc pl-5 space-y-1 text-xs text-muted">
            {keyPoints.map((point, i) => (
              <li key={i}>{point}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function ResearcherCard({
  notes,
  turn,
}: {
  notes: string | null | undefined;
  turn: DebateTurnView | undefined;
}) {
  const parsed = parseMessage<ResearchSummaryView>(turn?.message);
  const bodyText = notes || parsed?.summary || turn?.message || '';
  const catalysts = Array.isArray(parsed?.catalysts) ? parsed.catalysts : [];
  const watchouts = Array.isArray(parsed?.watchouts) ? parsed.watchouts : [];
  return (
    <div className="space-y-3">
      {bodyText && <ExpandableText text={bodyText} />}
      <PillRow label="Catalysts" items={catalysts} tone="success" />
      <PillRow label="Watchouts" items={watchouts} tone="warning" />
    </div>
  );
}

function RiskCard({
  verdict,
  turn,
}: {
  verdict: RiskVerdictView | null | undefined;
  turn: DebateTurnView | undefined;
}) {
  const fallback = parseMessage<RiskVerdictView>(turn?.message);
  const v = verdict ?? fallback;
  if (!v) {
    return turn?.message ? <ExpandableText text={turn.message} /> : null;
  }
  const portfolioRisk = formatPct(v.portfolio_risk_pct, 2);
  const suggestedSize = formatPct(v.suggested_size_pct, 1);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <StatusBadge
          status={v.allowed ? 'ok' : 'rejected'}
          label={v.allowed ? 'Risk OK' : 'Risk Blocked'}
        />
        {portfolioRisk && (
          <span className="text-xs text-muted">
            Portfolio risk <span className="font-mono text-white">{portfolioRisk}</span>
          </span>
        )}
        {suggestedSize && (
          <span className="text-xs text-muted">
            Suggested size <span className="font-mono text-white">{suggestedSize}</span>
          </span>
        )}
      </div>
      {v.summary && <ExpandableText text={v.summary} />}
      {v.reasons?.length > 0 && (
        <div>
          <SectionLabel>Reasons</SectionLabel>
          <ul className="list-disc pl-5 space-y-1 text-xs text-muted">
            {v.reasons.map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ul>
        </div>
      )}
      <PillRow label="Flagged correlations" items={v.flagged_correlations ?? []} tone="warning" />
    </div>
  );
}

function PortfolioCard({
  decision,
  turn,
}: {
  decision: TradeDecisionView | null | undefined;
  turn: DebateTurnView | undefined;
}) {
  const parsed = parseMessage<TradeDecisionView>(turn?.message);
  const d = decision ?? parsed;
  if (!d) {
    return turn?.message ? <ExpandableText text={turn.message} /> : null;
  }
  const mp = (d.monitor_plan ?? null) as Record<string, unknown> | null;
  const mpObjective = typeof mp?.objective === 'string' ? mp.objective : null;
  const mpDuration = typeof mp?.duration_minutes === 'number' ? mp.duration_minutes : null;
  const mpCadence = typeof mp?.base_cadence_seconds === 'number' ? mp.base_cadence_seconds : null;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={d.action} />
        {typeof d.confidence === 'number' && (
          <span className="text-xs text-muted">
            Confidence <span className="font-mono text-white">{(d.confidence * 100).toFixed(0)}%</span>
          </span>
        )}
      </div>
      {d.reasoning && (
        <div>
          <SectionLabel>Reasoning</SectionLabel>
          <ExpandableText text={d.reasoning} />
        </div>
      )}
      {d.dissenting_view && (
        <div>
          <SectionLabel>Counterpoint considered</SectionLabel>
          <ExpandableText text={d.dissenting_view} />
        </div>
      )}
      {(mpObjective || mpDuration || mpCadence) && (
        <div>
          <SectionLabel>Monitor plan</SectionLabel>
          <div className="text-xs text-muted space-y-1">
            {mpObjective && <p className="whitespace-pre-wrap">{mpObjective}</p>}
            {(mpDuration != null || mpCadence != null) && (
              <p className="font-mono">
                {mpDuration != null && <>Duration {mpDuration}m</>}
                {mpDuration != null && mpCadence != null && <> · </>}
                {mpCadence != null && <>Cadence {mpCadence}s</>}
              </p>
            )}
          </div>
        </div>
      )}
      {turn?.message && (
        <details className="text-[11px] text-muted">
          <summary className="cursor-pointer hover:text-white">Raw JSON</summary>
          <pre className="mt-1 p-2 bg-surface rounded font-mono overflow-x-auto max-h-60">
            {turn.message}
          </pre>
        </details>
      )}
    </div>
  );
}

export default function DebateStageCard({
  stage,
  turn,
  payload,
}: {
  stage: string;
  turn: DebateTurnView | undefined;
  payload: DebatePayloadView;
}) {
  if (!turn) return null;
  switch (stage) {
    case 'analyst_bull':
      return <AnalystCard thesis={payload.bull_case} turn={turn} />;
    case 'analyst_bear':
      return <AnalystCard thesis={payload.bear_case} turn={turn} />;
    case 'researcher':
      return <ResearcherCard notes={payload.researcher_notes} turn={turn} />;
    case 'risk_manager':
      return <RiskCard verdict={payload.risk_verdict} turn={turn} />;
    case 'portfolio_manager':
      return <PortfolioCard decision={payload.decision} turn={turn} />;
    default:
      return turn.message ? <ExpandableText text={turn.message} /> : null;
  }
}
