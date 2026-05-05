import { useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from './client';
import type { ControlSettings, ToolCacheEntry, UpstoxAuthorizeResponse, UpstoxTokenExchangeResponse } from '../types';

type RefreshScope = 'all' | 'missing' | 'stale';

export function useAddSymbol() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (symbol: string) =>
      apiFetch<{ ok: boolean; watchlist: string[] }>('/watchlist/symbols', {
        method: 'POST',
        body: JSON.stringify({ symbol }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['watchlist'] });
    },
  });
}

export function useRemoveSymbol() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (symbol: string) =>
      apiFetch<{ ok: boolean; watchlist: string[] }>(`/watchlist/symbols/${symbol}`, {
        method: 'DELETE',
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['watchlist'] });
    },
  });
}

export function useRefreshSymbolSnapshot() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (symbol: string) =>
      apiFetch<{ ok: boolean; requested: string[]; refreshed: { symbol: string; generated_at: string }[]; errors: { symbol: string; error: string }[] }>(
        `/watchlist/refresh/${symbol}`,
        { method: 'POST' },
      ),
    onSuccess: (_, symbol) => {
      qc.invalidateQueries({ queryKey: ['watchlist'] });
      qc.invalidateQueries({ queryKey: ['signals', symbol] });
      qc.invalidateQueries({ queryKey: ['portfolio'] });
      qc.invalidateQueries({ queryKey: ['overview'] });
      qc.invalidateQueries({ queryKey: ['health'] });
    },
  });
}

export function useRefreshWatchlistScope() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (scope: RefreshScope) =>
      apiFetch<{ ok: boolean; scope: RefreshScope; requested: string[]; refreshed: { symbol: string; generated_at: string }[]; errors: { symbol: string; error: string }[] }>(
        `/watchlist/refresh?scope=${scope}`,
        { method: 'POST' },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['watchlist'] });
      qc.invalidateQueries({ queryKey: ['signals'] });
      qc.invalidateQueries({ queryKey: ['portfolio'] });
      qc.invalidateQueries({ queryKey: ['overview'] });
      qc.invalidateQueries({ queryKey: ['health'] });
    },
  });
}

export function useTriggerDebate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (symbol: string) =>
      apiFetch<{ ok: boolean; symbol: string; event_id: string; request_id: string; message: string }>('/debates/trigger', {
        method: 'POST',
        body: JSON.stringify({ symbol }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['debates'] });
      qc.invalidateQueries({ queryKey: ['timeline'] });
      qc.invalidateQueries({ queryKey: ['manual-debate-runs'] });
    },
  });
}

export function useRefreshStockTool(symbol: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { tool: string; confirmed?: boolean }) =>
      apiFetch<ToolCacheEntry>(
        `/stock/${symbol}/tools/${input.tool}/refresh${input.confirmed ? '?confirmed=true' : ''}`,
        { method: 'POST' },
      ),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['stock', symbol] });
    },
  });
}

export function usePause() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiFetch<{ ok: boolean }>('/control/pause', { method: 'POST' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['overview'] });
      qc.invalidateQueries({ queryKey: ['health'] });
    },
  });
}

export function useResume() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiFetch<{ ok: boolean }>('/control/resume', { method: 'POST' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['overview'] });
      qc.invalidateQueries({ queryKey: ['health'] });
    },
  });
}

export function useKill() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => apiFetch<{ ok: boolean }>('/control/kill', { method: 'POST' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['overview'] });
      qc.invalidateQueries({ queryKey: ['portfolio'] });
      qc.invalidateQueries({ queryKey: ['health'] });
    },
  });
}

export function useUpdateControlSettings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { debate_daily_limit: number }) =>
      apiFetch<ControlSettings>('/control/settings', {
        method: 'PUT',
        body: JSON.stringify(input),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['control-settings'] });
      qc.invalidateQueries({ queryKey: ['overview'] });
    },
  });
}

export function useAdjustCash() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { amount: number; type: 'deposit' | 'withdraw'; note?: string }) =>
      apiFetch<{ ok: boolean; event_id: string; type: string; amount: number }>('/portfolio/adjust-cash', {
        method: 'POST',
        body: JSON.stringify(input),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['portfolio'] });
      qc.invalidateQueries({ queryKey: ['overview'] });
      qc.invalidateQueries({ queryKey: ['timeline'] });
    },
  });
}

export function useCreateUpstoxAuthorizeUrl() {
  return useMutation({
    mutationFn: () => apiFetch<UpstoxAuthorizeResponse>('/health/upstox/authorize'),
  });
}

export function useExchangeUpstoxToken() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (input: { code?: string; redirect_url?: string }) =>
      apiFetch<UpstoxTokenExchangeResponse>('/health/upstox/exchange', {
        method: 'POST',
        body: JSON.stringify(input),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['health'] });
      qc.invalidateQueries({ queryKey: ['overview'] });
      qc.invalidateQueries({ queryKey: ['timeline'] });
    },
  });
}
