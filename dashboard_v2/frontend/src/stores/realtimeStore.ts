import type { QueryClient } from '@tanstack/react-query';
import { create } from 'zustand';
import { SSEClient, type SSEEvent } from '../api/sse';
import type { Quote, QuotesResponse } from '../types';

export type NewsEventStage =
  | 'ingest'
  | 'groq_gate'
  | 'gemini_deep_pass'
  | 'analysis'
  | 'brief'
  | 'trigger'
  | 'debate'
  | 'execution';

export interface NewsEventLog {
  key: string;
  stage: NewsEventStage;
  status?: string;
  headline_id?: string;
  symbol?: string;
  source?: string;
  title?: string;
  latency_ms?: number | null;
  received_at: number;
  event_type: string;
}

const NEWS_EVENT_BUFFER_LIMIT = 50;

interface RealtimeState {
  connected: boolean;
  lastEvent: SSEEvent | null;
  eventCount: number;
  newsEvents: NewsEventLog[];
  client: SSEClient | null;
  init: (queryClient: QueryClient) => void;
  destroy: () => void;
}

function patchQuote(queryClient: QueryClient, patch: Partial<Quote> & { symbol: string }) {
  const entries = queryClient.getQueriesData<QuotesResponse>({ queryKey: ['quotes'] });
  for (const [key, data] of entries) {
    if (!data) continue;
    let changed = false;
    const nextQuotes = data.quotes.map((q) => {
      if (q.symbol !== patch.symbol) return q;
      changed = true;
      return { ...q, ...patch };
    });
    if (changed) {
      queryClient.setQueryData(key, { ...data, quotes: nextQuotes });
    }
  }
}

function extractNewsEventLog(event: SSEEvent): NewsEventLog | null {
  const data = (event.data ?? {}) as Record<string, unknown>;
  const received_at = Date.now();
  const baseKey = `${event.event}:${received_at}:${Math.random().toString(36).slice(2, 7)}`;

  const readString = (value: unknown): string | undefined => {
    if (typeof value === 'string' && value.length > 0) return value;
    return undefined;
  };
  const readNumber = (value: unknown): number | undefined => {
    if (typeof value === 'number' && Number.isFinite(value)) return value;
    return undefined;
  };

  switch (event.event) {
    case 'news_raw': {
      return {
        key: baseKey,
        stage: 'ingest',
        event_type: 'news_raw',
        headline_id: readString(data.id),
        source: readString(data.source),
        title: readString(data.title),
        received_at,
      };
    }
    case 'news_analysis_run': {
      const stage = readString(data.stage) ?? 'analysis';
      const mapped: NewsEventStage =
        stage === 'groq_gate' || stage === 'gemini_deep_pass' ? stage : 'analysis';
      return {
        key: baseKey,
        stage: mapped,
        event_type: 'news_analysis_run',
        status: readString(data.status),
        headline_id: readString(data.headline_id),
        latency_ms: readNumber(data.latency_ms) ?? null,
        received_at,
      };
    }
    case 'news_brief': {
      const tickers = Array.isArray(data.tickers) ? (data.tickers as unknown[]) : [];
      const firstTicker = tickers.find((t): t is string => typeof t === 'string' && t.length > 0);
      return {
        key: baseKey,
        stage: 'brief',
        event_type: 'news_brief',
        headline_id: readString(data.headline_id),
        symbol: firstTicker,
        received_at,
      };
    }
    case 'debate_update': {
      const headlineId = readString(data.headline_id);
      if (!headlineId) return null;
      return {
        key: baseKey,
        stage: 'debate',
        event_type: 'debate_update',
        headline_id: headlineId,
        symbol: readString(data.symbol),
        status: readString(data.decision_action) ?? readString(data.status),
        received_at,
      };
    }
    case 'system_event': {
      const eventType = readString(data.event_type);
      if (!eventType) return null;
      const payload = (data.payload ?? {}) as Record<string, unknown>;
      const headlineId =
        readString(payload.headline_id) ??
        readString((payload.trigger_details as Record<string, unknown> | undefined)?.headline_id);
      if (!headlineId) return null;
      if (eventType === 'trigger') {
        return {
          key: baseKey,
          stage: 'trigger',
          event_type: 'system_event:trigger',
          headline_id: headlineId,
          symbol: readString(data.symbol),
          received_at,
        };
      }
      if (eventType === 'fill' || eventType === 'order_submitted') {
        return {
          key: baseKey,
          stage: 'execution',
          event_type: `system_event:${eventType}`,
          headline_id: headlineId,
          symbol: readString(data.symbol),
          status: eventType === 'fill' ? 'executed' : 'submitted',
          received_at,
        };
      }
      return null;
    }
    default:
      return null;
  }
}

export const useRealtimeStore = create<RealtimeState>((set, get) => ({
  connected: false,
  lastEvent: null,
  eventCount: 0,
  newsEvents: [],
  client: null,

  init: (queryClient) => {
    if (get().client) return;

    const client = new SSEClient('/api/events/stream');

    client.onEvent((event) => {
      const newsLog = extractNewsEventLog(event);
      set((state) => ({
        lastEvent: event,
        eventCount: state.eventCount + 1,
        connected: true,
        newsEvents: newsLog
          ? [newsLog, ...state.newsEvents].slice(0, NEWS_EVENT_BUFFER_LIMIT)
          : state.newsEvents,
      }));

      // Invalidate relevant query caches based on event type
      switch (event.event) {
        case 'system_event':
          queryClient.invalidateQueries({ queryKey: ['timeline'] });
          queryClient.invalidateQueries({ queryKey: ['overview'] });
          queryClient.invalidateQueries({ queryKey: ['manual-debate-runs'] });
          break;
        case 'news_raw':
        case 'news_analysis_run':
        case 'news_brief': {
          queryClient.invalidateQueries({ queryKey: ['news'] });
          queryClient.invalidateQueries({ queryKey: ['news-sources'] });
          const symbol = (event.data as { symbol?: string } | null)?.symbol;
          if (symbol) queryClient.invalidateQueries({ queryKey: ['stock', symbol] });
          break;
        }
        case 'debate_update': {
          queryClient.invalidateQueries({ queryKey: ['debates'] });
          queryClient.invalidateQueries({ queryKey: ['debate'] });
          queryClient.invalidateQueries({ queryKey: ['manual-debate-runs'] });
          const symbol = (event.data as { symbol?: string } | null)?.symbol;
          if (symbol) queryClient.invalidateQueries({ queryKey: ['stock', symbol] });
          break;
        }
        case 'portfolio_snapshot':
          queryClient.invalidateQueries({ queryKey: ['portfolio'] });
          queryClient.invalidateQueries({ queryKey: ['overview'] });
          break;
        case 'signal_update': {
          queryClient.invalidateQueries({ queryKey: ['watchlist'] });
          queryClient.invalidateQueries({ queryKey: ['signals'] });
          const symbol = (event.data as { symbol?: string } | null)?.symbol;
          if (symbol) queryClient.invalidateQueries({ queryKey: ['stock', symbol] });
          break;
        }
        case 'heartbeat':
          queryClient.invalidateQueries({ queryKey: ['health'] });
          queryClient.invalidateQueries({ queryKey: ['overview'] });
          queryClient.invalidateQueries({ queryKey: ['news-sources'] });
          break;
        case 'quote_update': {
          const data = event.data as Partial<Quote> & { symbol?: string } | null;
          if (data && data.symbol) {
            patchQuote(queryClient, data as Partial<Quote> & { symbol: string });
          }
          break;
        }
        case 'tool_cache_update': {
          const symbol = (event.data as { symbol?: string } | null)?.symbol;
          if (symbol) queryClient.invalidateQueries({ queryKey: ['stock', symbol] });
          break;
        }
      }
    });

    client.connect();
    set({ client, connected: false });

    const interval = setInterval(() => {
      set({ connected: client.connected });
    }, 2000);

    (client as unknown as Record<string, unknown>)._statusInterval = interval;
  },

  destroy: () => {
    const { client } = get();
    if (client) {
      const interval = (client as unknown as Record<string, unknown>)._statusInterval as number | undefined;
      if (interval) clearInterval(interval);
      client.disconnect();
      set({ client: null, connected: false });
    }
  },
}));
