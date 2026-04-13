import { create } from 'zustand';
import { SSEClient, type SSEEvent } from '../api/sse';

interface RealtimeState {
  connected: boolean;
  lastEvent: SSEEvent | null;
  eventCount: number;
  client: SSEClient | null;
  init: (queryClient: { invalidateQueries: (opts: { queryKey: string[] }) => void }) => void;
  destroy: () => void;
}

export const useRealtimeStore = create<RealtimeState>((set, get) => ({
  connected: false,
  lastEvent: null,
  eventCount: 0,
  client: null,

  init: (queryClient) => {
    if (get().client) return;

    const client = new SSEClient('/api/events/stream');

    client.onEvent((event) => {
      set((state) => ({
        lastEvent: event,
        eventCount: state.eventCount + 1,
        connected: true,
      }));

      // Invalidate relevant query caches based on event type
      switch (event.event) {
        case 'system_event':
          queryClient.invalidateQueries({ queryKey: ['timeline'] });
          queryClient.invalidateQueries({ queryKey: ['overview'] });
          break;
        case 'news_raw':
        case 'news_analysis_run':
        case 'news_brief':
          queryClient.invalidateQueries({ queryKey: ['news'] });
          queryClient.invalidateQueries({ queryKey: ['news-sources'] });
          break;
        case 'debate_update':
          queryClient.invalidateQueries({ queryKey: ['debates'] });
          queryClient.invalidateQueries({ queryKey: ['debate'] });
          break;
        case 'portfolio_snapshot':
          queryClient.invalidateQueries({ queryKey: ['portfolio'] });
          queryClient.invalidateQueries({ queryKey: ['overview'] });
          break;
        case 'signal_update':
          queryClient.invalidateQueries({ queryKey: ['watchlist'] });
          queryClient.invalidateQueries({ queryKey: ['signals'] });
          break;
        case 'heartbeat':
          queryClient.invalidateQueries({ queryKey: ['health'] });
          queryClient.invalidateQueries({ queryKey: ['overview'] });
          queryClient.invalidateQueries({ queryKey: ['news-sources'] });
          break;
      }
    });

    client.connect();
    set({ client, connected: false });

    // Poll connection status
    const interval = setInterval(() => {
      set({ connected: client.connected });
    }, 2000);

    // Store the interval for cleanup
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
