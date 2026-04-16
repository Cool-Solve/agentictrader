import { useEffect, useRef, useState } from 'react';
import type { Quote } from '../types';

type Props = {
  quote: Quote | null | undefined;
  fallbackPrice: number | null | undefined;
};

export default function LivePriceCell({ quote, fallbackPrice }: Props) {
  const price = quote?.last_price ?? fallbackPrice ?? null;
  const prevRef = useRef<number | null>(null);
  const [flash, setFlash] = useState<'up' | 'down' | null>(null);

  useEffect(() => {
    if (price == null) return;
    const prev = prevRef.current;
    if (prev != null && prev !== price) {
      setFlash(price > prev ? 'up' : 'down');
      const t = setTimeout(() => setFlash(null), 600);
      prevRef.current = price;
      return () => clearTimeout(t);
    }
    prevRef.current = price;
  }, [price]);

  if (price == null) {
    return <span className="text-muted">-</span>;
  }

  const changePct = quote?.day_change_pct ?? null;
  const changeColor =
    changePct == null ? 'text-muted' : changePct > 0 ? 'text-success' : changePct < 0 ? 'text-danger' : 'text-muted';
  const flashBg =
    flash === 'up' ? 'bg-success/20' : flash === 'down' ? 'bg-danger/20' : 'bg-transparent';

  return (
    <div className={`inline-flex flex-col transition-colors duration-500 rounded px-1 ${flashBg}`}>
      <span className="font-mono text-white">{price.toFixed(2)}</span>
      {changePct != null && (
        <span className={`font-mono text-xs ${changeColor}`}>
          {changePct > 0 ? '+' : ''}
          {changePct.toFixed(2)}%
        </span>
      )}
    </div>
  );
}
