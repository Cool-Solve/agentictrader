export type SSEEvent = {
  event: string;
  data: unknown;
};

type SSEHandler = (event: SSEEvent) => void;

export class SSEClient {
  private eventSource: EventSource | null = null;
  private handlers: SSEHandler[] = [];
  private url: string;
  private reconnectTimer: number | null = null;

  constructor(url: string) {
    this.url = url;
  }

  connect() {
    if (this.eventSource) return;

    this.eventSource = new EventSource(this.url);

    const eventTypes = [
      'system_event',
      'news_raw',
      'news_analysis_run',
      'news_brief',
      'debate_update',
      'portfolio_snapshot',
      'signal_update',
      'heartbeat',
      'quote_update',
      'tool_cache_update',
    ];

    for (const type of eventTypes) {
      this.eventSource.addEventListener(type, (e: MessageEvent) => {
        try {
          const data = JSON.parse(e.data);
          const event: SSEEvent = { event: type, data };
          for (const handler of this.handlers) {
            handler(event);
          }
        } catch {
          // ignore parse errors
        }
      });
    }

    this.eventSource.onerror = () => {
      this.eventSource?.close();
      this.eventSource = null;
      // Reconnect after 3 seconds
      this.reconnectTimer = window.setTimeout(() => this.connect(), 3000);
    };
  }

  disconnect() {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    this.eventSource?.close();
    this.eventSource = null;
  }

  onEvent(handler: SSEHandler) {
    this.handlers.push(handler);
    return () => {
      this.handlers = this.handlers.filter((h) => h !== handler);
    };
  }

  get connected() {
    return this.eventSource?.readyState === EventSource.OPEN;
  }
}
