import { useMutation, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from './client';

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
      apiFetch<{ ok: boolean; symbol: string; message: string }>('/debates/trigger', {
        method: 'POST',
        body: JSON.stringify({ symbol }),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['debates'] });
      qc.invalidateQueries({ queryKey: ['timeline'] });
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
