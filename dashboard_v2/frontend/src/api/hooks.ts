import { useQuery } from '@tanstack/react-query';
import { apiFetch } from './client';
import type {
  OverviewData,
  WatchlistRow,
  SignalDetails,
  PortfolioData,
  NewsItem,
  NewsSourceStatus,
  DebateSummary,
  DebateDetail,
  SystemEvent,
  HealthData,
  ToolMetric,
  LineageData,
} from '../types';

export function useOverview() {
  return useQuery<OverviewData>({
    queryKey: ['overview'],
    queryFn: () => apiFetch('/overview'),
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

export function useNews(symbol?: string | null) {
  const params = new URLSearchParams();
  if (symbol) params.set('symbol', symbol);
  const qs = params.toString();
  return useQuery<NewsItem[]>({
    queryKey: ['news', symbol ?? ''],
    queryFn: () => apiFetch(`/news${qs ? `?${qs}` : ''}`),
    refetchInterval: 30_000,
  });
}

export function useNewsSources() {
  return useQuery<NewsSourceStatus[]>({
    queryKey: ['news-sources'],
    queryFn: () => apiFetch('/news/sources'),
    refetchInterval: 30_000,
  });
}

export function useDebates(symbol?: string | null) {
  const params = new URLSearchParams();
  if (symbol) params.set('symbol', symbol);
  const qs = params.toString();
  return useQuery<DebateSummary[]>({
    queryKey: ['debates', symbol ?? ''],
    queryFn: () => apiFetch(`/debates${qs ? `?${qs}` : ''}`),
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

export function useTools() {
  return useQuery<ToolMetric[]>({
    queryKey: ['tools'],
    queryFn: () => apiFetch('/tools'),
    refetchInterval: 60_000,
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
