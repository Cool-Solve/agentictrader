import { keepPreviousData, useQuery } from '@tanstack/react-query';
import { apiFetch } from './client';
import type {
  ControlSettings,
  OverviewData,
  WatchlistRow,
  SignalDetails,
  PortfolioData,
  NewsPageData,
  NewsSourceStatus,
  DebatePageData,
  DebateDetail,
  ManualDebateRun,
  SystemEvent,
  HealthData,
  NewsBackfillGapsData,
  ToolMetric,
  LineageData,
  PendingQueueData,
  QuotesResponse,
  StockDetail,
  CandlesResponse,
} from '../types';

export function useOverview() {
  return useQuery<OverviewData>({
    queryKey: ['overview'],
    queryFn: () => apiFetch('/overview'),
    refetchInterval: 30_000,
  });
}

export function useControlSettings() {
  return useQuery<ControlSettings>({
    queryKey: ['control-settings'],
    queryFn: () => apiFetch('/control/settings'),
    refetchInterval: 30_000,
  });
}

export function useWatchlist() {
  return useQuery<WatchlistRow[]>({
    queryKey: ['watchlist'],
    queryFn: () => apiFetch('/watchlist'),
    refetchInterval: 30_000,
  });
}

export function useQuotes(symbols: string[]) {
  const key = [...symbols].map((s) => s.toUpperCase()).sort().join(',');
  return useQuery<QuotesResponse>({
    queryKey: ['quotes', key],
    queryFn: () =>
      apiFetch(`/quotes${key ? `?symbols=${encodeURIComponent(key)}` : ''}`),
    enabled: symbols.length > 0,
    refetchInterval: 10_000,
    staleTime: 4_000,
  });
}

export function useStockDetail(symbol: string | null) {
  return useQuery<StockDetail>({
    queryKey: ['stock', symbol],
    queryFn: () => apiFetch(`/stock/${symbol}`),
    enabled: !!symbol,
    refetchInterval: 30_000,
  });
}

export function useStockCandles(
  symbol: string | null,
  lookback = 120,
  interval = 'day',
  days?: number,
) {
  const params = new URLSearchParams();
  params.set('lookback', String(lookback));
  params.set('interval', interval);
  if (days !== undefined) params.set('days', String(days));
  return useQuery<CandlesResponse>({
    queryKey: ['stock-candles', symbol, lookback, interval],
    queryFn: () => apiFetch(`/stock/${symbol}/candles?${params.toString()}`),
    enabled: !!symbol,
    refetchInterval: 60_000,
    staleTime: 30_000,
    placeholderData: keepPreviousData,
  });
}

export function useSignals(symbol: string | null) {
  return useQuery<SignalDetails>({
    queryKey: ['signals', symbol],
    queryFn: () => apiFetch(`/signals/${symbol}`),
    enabled: !!symbol,
  });
}

export function usePortfolio() {
  return useQuery<PortfolioData>({
    queryKey: ['portfolio'],
    queryFn: () => apiFetch('/portfolio'),
    refetchInterval: 30_000,
  });
}

type NewsQueryOptions = {
  symbol?: string | null;
  source?: string | null;
  status?: string | null;
  queryText?: string | null;
  page?: number;
  pageSize?: number;
  allItems?: boolean;
};

export function useNews(options?: NewsQueryOptions) {
  const params = new URLSearchParams();
  if (options?.symbol) params.set('symbol', options.symbol);
  if (options?.source) params.set('source', options.source);
  if (options?.status) params.set('status', options.status);
  if (options?.queryText) params.set('q', options.queryText);
  if (options?.page && options.page > 1) params.set('page', String(options.page));
  if (options?.pageSize) params.set('page_size', String(options.pageSize));
  if (options?.allItems) params.set('all_items', 'true');
  const qs = params.toString();
  return useQuery<NewsPageData>({
    queryKey: [
      'news',
      options?.symbol ?? '',
      options?.source ?? '',
      options?.status ?? '',
      options?.queryText ?? '',
      options?.page ?? 1,
      options?.pageSize ?? 50,
      options?.allItems ?? false,
    ],
    queryFn: () => apiFetch(`/news${qs ? `?${qs}` : ''}`),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
  });
}

export function useNewsSources(options?: NewsQueryOptions) {
  const params = new URLSearchParams();
  if (options?.symbol) params.set('symbol', options.symbol);
  if (options?.source) params.set('source', options.source);
  if (options?.status) params.set('status', options.status);
  if (options?.queryText) params.set('q', options.queryText);
  if (options?.page && options.page > 1) params.set('page', String(options.page));
  if (options?.pageSize) params.set('page_size', String(options.pageSize));
  if (options?.allItems) params.set('all_items', 'true');
  const qs = params.toString();
  return useQuery<NewsSourceStatus[]>({
    queryKey: [
      'news-sources',
      options?.symbol ?? '',
      options?.source ?? '',
      options?.status ?? '',
      options?.queryText ?? '',
      options?.page ?? 1,
      options?.pageSize ?? 50,
      options?.allItems ?? false,
    ],
    queryFn: () => apiFetch(`/news/sources${qs ? `?${qs}` : ''}`),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
  });
}

type DebateQueryOptions = {
  symbol?: string | null;
  page?: number;
  pageSize?: number;
};

export function useDebates(options?: DebateQueryOptions) {
  const params = new URLSearchParams();
  if (options?.symbol) params.set('symbol', options.symbol);
  if (options?.page && options.page > 1) params.set('page', String(options.page));
  if (options?.pageSize) params.set('page_size', String(options.pageSize));
  const qs = params.toString();
  return useQuery<DebatePageData>({
    queryKey: ['debates', options?.symbol ?? '', options?.page ?? 1, options?.pageSize ?? 50],
    queryFn: () => apiFetch(`/debates${qs ? `?${qs}` : ''}`),
    placeholderData: keepPreviousData,
    refetchInterval: 30_000,
  });
}

export function useDebateDetail(debateId: string | null) {
  return useQuery<DebateDetail>({
    queryKey: ['debate', debateId],
    queryFn: () => apiFetch(`/debates/${debateId}`),
    enabled: !!debateId,
    refetchInterval: 30_000,
  });
}

export function useManualDebateRuns(limit = 10) {
  return useQuery<ManualDebateRun[]>({
    queryKey: ['manual-debate-runs', limit],
    queryFn: () => apiFetch(`/debates/manual-runs?limit=${limit}`),
    refetchInterval: 15_000,
  });
}

export function useTimeline(filters?: { symbol?: string; event_type?: string; level?: string; debate_id?: string }) {
  const params = new URLSearchParams();
  if (filters?.symbol) params.set('symbol', filters.symbol);
  if (filters?.event_type) params.set('event_type', filters.event_type);
  if (filters?.level) params.set('level', filters.level);
  if (filters?.debate_id) params.set('debate_id', filters.debate_id);
  const qs = params.toString();
  return useQuery<SystemEvent[]>({
    queryKey: ['timeline', filters?.symbol ?? '', filters?.event_type ?? '', filters?.level ?? '', filters?.debate_id ?? ''],
    queryFn: () => apiFetch(`/timeline${qs ? `?${qs}` : ''}`),
    refetchInterval: 30_000,
  });
}

export function useHealth() {
  return useQuery<HealthData>({
    queryKey: ['health'],
    queryFn: () => apiFetch('/health'),
    refetchInterval: 30_000,
  });
}

export function useNewsBackfillGaps(days = 7) {
  return useQuery<NewsBackfillGapsData>({
    queryKey: ['health', 'gaps', days],
    queryFn: () => apiFetch(`/health/gaps?days=${days}`),
    refetchInterval: 60_000,
  });
}

export function useTools() {
  return useQuery<ToolMetric[]>({
    queryKey: ['tools'],
    queryFn: () => apiFetch('/tools'),
    refetchInterval: 60_000,
  });
}

export function useQueue(options?: { status?: string | null; symbol?: string | null }) {
  const params = new URLSearchParams();
  if (options?.status) params.set('status', options.status);
  if (options?.symbol) params.set('symbol', options.symbol);
  const qs = params.toString();
  return useQuery<PendingQueueData>({
    queryKey: ['queue', options?.status ?? '', options?.symbol ?? ''],
    queryFn: () => apiFetch(`/queue${qs ? `?${qs}` : ''}`),
    refetchInterval: 15_000,
  });
}

export function useLineage(params: {
  headline_id?: string;
  brief_id?: string;
  symbol?: string;
  debate_id?: string;
  trade_id?: string;
}) {
  const qs = new URLSearchParams();
  if (params.headline_id) qs.set('headline_id', params.headline_id);
  if (params.brief_id) qs.set('brief_id', params.brief_id);
  if (params.symbol) qs.set('symbol', params.symbol);
  if (params.debate_id) qs.set('debate_id', params.debate_id);
  if (params.trade_id) qs.set('trade_id', params.trade_id);
  const query = qs.toString();
  const hasParams = Object.values(params).some(Boolean);
  return useQuery<LineageData>({
    queryKey: ['lineage', query],
    queryFn: () => apiFetch(`/lineage?${query}`),
    enabled: hasParams,
  });
}
