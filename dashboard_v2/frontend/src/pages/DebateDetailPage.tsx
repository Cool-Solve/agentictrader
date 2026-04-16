import { useEffect, useMemo } from 'react';
import { useParams, useSearchParams } from 'react-router';
import { useDebateDetail, useLineage, useTimeline } from '../api/hooks';
import Tabs, { type TabDef } from '../components/Tabs';
import DebateHeader from '../components/debate/DebateHeader';
import OverviewTab from '../components/debate/tabs/OverviewTab';
import TriggerTab from '../components/debate/tabs/TriggerTab';
import StagesTab from '../components/debate/tabs/StagesTab';
import ToolsTab from '../components/debate/tabs/ToolsTab';
import EventsTab from '../components/debate/tabs/EventsTab';
import ExecutionTab from '../components/debate/tabs/ExecutionTab';
import ErrorsTab from '../components/debate/tabs/ErrorsTab';
import { collectErrors } from '../components/debate/errorAggregator';

type TabId = 'overview' | 'trigger' | 'stages' | 'tools' | 'events' | 'execution' | 'errors';

const VALID_TABS: TabId[] = ['overview', 'trigger', 'stages', 'tools', 'events', 'execution', 'errors'];

function isTabId(v: string | null): v is TabId {
  return v != null && (VALID_TABS as string[]).includes(v);
}

export default function DebateDetailPage() {
  const { debateId } = useParams<{ debateId: string }>();
  const [searchParams, setSearchParams] = useSearchParams();

  const { data: detail, isLoading, error } = useDebateDetail(debateId ?? null);
  const { data: timeline, isLoading: timelineLoading } = useTimeline(
    debateId ? { debate_id: debateId } : undefined,
  );
  const triggerContext =
    (detail?.payload as Record<string, unknown> | undefined)?.trigger_context;
  const headlineIdFromTrigger =
    triggerContext && typeof triggerContext === 'object' && !Array.isArray(triggerContext)
      ? (() => {
          const v = (triggerContext as Record<string, unknown>).headline_id;
          return typeof v === 'string' && v ? v : undefined;
        })()
      : undefined;

  const { data: lineage, isLoading: lineageLoading } = useLineage(
    debateId
      ? {
          debate_id: debateId,
          ...(headlineIdFromTrigger ? { headline_id: headlineIdFromTrigger } : {}),
        }
      : {},
  );

  const errors = useMemo(
    () => collectErrors({ detail, timeline, lineage }),
    [detail, timeline, lineage],
  );
  const errorCount = errors.length;
  const criticalCount = errors.filter((e) => e.severity === 'error').length;

  const status =
    detail?.payload && typeof detail.payload.status === 'string' ? detail.payload.status : null;

  const tabParam = searchParams.get('tab');
  const urlTab: TabId | null = isTabId(tabParam) ? tabParam : null;
  const activeTab: TabId = urlTab ?? (status === 'failed' && errorCount > 0 ? 'errors' : 'overview');

  useEffect(() => {
    if (urlTab == null && status === 'failed' && errorCount > 0) {
      // Leave URL unchanged — default to errors implicitly. Setting URL would dirty history.
    }
  }, [urlTab, status, errorCount]);

  const setTab = (next: string) => {
    const params = new URLSearchParams(searchParams);
    params.set('tab', next);
    setSearchParams(params, { replace: true });
  };

  const updateToolFilters = (next: { filter: string; stage: string; search: string }) => {
    const params = new URLSearchParams(searchParams);
    if (next.filter && next.filter !== 'all') params.set('tool_filter', next.filter);
    else params.delete('tool_filter');
    if (next.stage) params.set('tool_stage', next.stage);
    else params.delete('tool_stage');
    if (next.search) params.set('tool_q', next.search);
    else params.delete('tool_q');
    setSearchParams(params, { replace: true });
  };

  const toolCallsCount = detail?.tool_calls?.length ?? 0;
  const toolErrorCount =
    detail?.tool_calls?.filter((tc) => {
      const err = (tc as Record<string, unknown>).error;
      return typeof err === 'string' && err.length > 0;
    }).length ?? 0;
  const eventCount = timeline?.length ?? 0;
  const eventErrorCount = timeline?.filter((e) => e.level === 'error').length ?? 0;
  const tradeCount = lineage?.flow?.execution?.trade_count ?? lineage?.trades?.length ?? 0;
  const hasHeadline = Boolean(
    lineage?.flow?.headline?.headline_id ||
      (detail?.payload as Record<string, unknown> | undefined)?.trigger_context,
  );

  if (isLoading) return <div className="animate-pulse bg-surface-light h-60 rounded-lg" />;
  if (error) return <div className="text-danger text-sm">{error.message}</div>;
  if (!detail) return <p className="text-muted text-sm">Debate not found.</p>;

  const tabs: TabDef[] = [
    { id: 'overview', label: 'Overview' },
    { id: 'trigger', label: 'Trigger', count: hasHeadline ? null : null },
    { id: 'stages', label: 'Stages' },
    {
      id: 'tools',
      label: 'Tools',
      count: toolCallsCount > 0 ? toolCallsCount : null,
      tone: toolErrorCount > 0 ? 'error' : 'default',
    },
    {
      id: 'events',
      label: 'Events',
      count: eventCount > 0 ? eventCount : null,
      tone: eventErrorCount > 0 ? 'error' : 'default',
    },
    {
      id: 'execution',
      label: 'Execution',
      count: tradeCount > 0 ? tradeCount : null,
    },
    {
      id: 'errors',
      label: 'Errors',
      count: errorCount > 0 ? errorCount : null,
      tone: criticalCount > 0 ? 'error' : errorCount > 0 ? 'warning' : 'default',
    },
  ];

  type QuickLink = { label: string; count: number; tone: 'error' | 'warning' | 'accent' | 'muted'; tab: string };
  const quickLinks: QuickLink[] = [
    toolErrorCount > 0
      ? { label: 'Tool errors', count: toolErrorCount, tone: 'error', tab: 'tools' }
      : null,
    eventErrorCount > 0
      ? { label: 'Event errors', count: eventErrorCount, tone: 'error', tab: 'events' }
      : null,
    tradeCount > 0
      ? { label: 'Trades', count: tradeCount, tone: 'accent', tab: 'execution' }
      : null,
    hasHeadline
      ? { label: 'Source news', count: 1, tone: 'muted', tab: 'trigger' }
      : null,
  ].filter((x): x is QuickLink => x != null);

  const toolFilter = (searchParams.get('tool_filter') as 'errors' | 'cached' | 'uncached' | null) ?? 'all';
  const toolStage = searchParams.get('tool_stage') ?? '';
  const toolSearch = searchParams.get('tool_q') ?? '';

  return (
    <div>
      <DebateHeader detail={detail} isLive={status === 'running'} />

      <Tabs tabs={tabs} active={activeTab} onChange={setTab} />

      <div className="mt-4">
        {activeTab === 'overview' && (
          <OverviewTab detail={detail} quickLinks={quickLinks} onJump={setTab} />
        )}
        {activeTab === 'trigger' && <TriggerTab detail={detail} lineage={lineage} />}
        {activeTab === 'stages' && <StagesTab detail={detail} />}
        {activeTab === 'tools' && (
          <ToolsTab
            detail={detail}
            initialFilter={toolFilter}
            initialStage={toolStage}
            initialSearch={toolSearch}
            onFilterChange={updateToolFilters}
          />
        )}
        {activeTab === 'events' && <EventsTab events={timeline} isLoading={timelineLoading} />}
        {activeTab === 'execution' && (
          <ExecutionTab
            detail={detail}
            lineage={lineage}
            isLoading={lineageLoading}
            timeline={timeline}
          />
        )}
        {activeTab === 'errors' && <ErrorsTab errors={errors} onJump={setTab} />}
      </div>
    </div>
  );
}
