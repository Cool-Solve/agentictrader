import { useRealtimeStore } from '../stores/realtimeStore';

export default function LiveIndicator() {
  const connected = useRealtimeStore((s) => s.connected);
  const eventCount = useRealtimeStore((s) => s.eventCount);

  return (
    <div className="flex items-center gap-2">
      <div className="relative">
        <div className={`w-2 h-2 rounded-full ${connected ? 'bg-success' : 'bg-danger'}`} />
        {connected && (
          <div className="absolute inset-0 w-2 h-2 rounded-full bg-success animate-ping opacity-40" />
        )}
      </div>
      <span className="text-xs text-muted">
        {connected ? 'Live' : 'Disconnected'}
        {eventCount > 0 && ` (${eventCount})`}
      </span>
    </div>
  );
}
