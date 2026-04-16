export type ParseResult<T> = { ok: true; value: T } | { ok: false; error: string; raw: string };

export function parseMessageSafe<T>(message: string | undefined): ParseResult<T> {
  if (!message) return { ok: false, error: 'Empty message', raw: '' };
  try {
    const parsed = JSON.parse(message);
    if (parsed && typeof parsed === 'object') return { ok: true, value: parsed as T };
    return { ok: false, error: 'Message is not a JSON object', raw: message };
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : 'JSON parse failed', raw: message };
  }
}

export function parseMessage<T>(message: string | undefined): T | null {
  const r = parseMessageSafe<T>(message);
  return r.ok ? r.value : null;
}

export function formatPct(value: number | null | undefined, fractionDigits = 0): string | null {
  if (value == null || Number.isNaN(value)) return null;
  return `${(value * 100).toFixed(fractionDigits)}%`;
}

export function formatIST(iso: string | null | undefined): string {
  if (!iso) return '-';
  try {
    return new Date(iso).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' });
  } catch {
    return iso;
  }
}

export function formatRelativeIST(iso: string | null | undefined): string {
  if (!iso) return '-';
  try {
    const d = new Date(iso);
    const diff = Date.now() - d.getTime();
    const s = Math.round(diff / 1000);
    if (s < 60) return `${s}s ago`;
    const m = Math.round(s / 60);
    if (m < 60) return `${m}m ago`;
    const h = Math.round(m / 60);
    if (h < 48) return `${h}h ago`;
    const days = Math.round(h / 24);
    return `${days}d ago`;
  } catch {
    return iso;
  }
}
