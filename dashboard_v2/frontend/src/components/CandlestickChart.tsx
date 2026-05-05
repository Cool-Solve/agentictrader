import { useEffect, useRef, useState, useMemo } from 'react';
import {
  createChart,
  type IChartApi,
  type ISeriesApi,
  type CandlestickData,
  type HistogramData,
  type SeriesMarker,
  type Time,
  ColorType,
  CrosshairMode,
} from 'lightweight-charts';
import type { Candle, NewsItem, TimeframePreset } from '../types';

export const TIMEFRAMES: TimeframePreset[] = [
  { id: '1H', label: '1H', interval: '1m', lookback: 60, days: 1 },
  { id: '1D', label: '1D', interval: '5m', lookback: 80, days: 2 },
  { id: '1W', label: '1W', interval: '15m', lookback: 150, days: 7 },
  { id: '1M', label: '1M', interval: 'day', lookback: 30, days: 45 },
  { id: '3M', label: '3M', interval: 'day', lookback: 90, days: 135 },
  { id: '1Y', label: '1Y', interval: 'day', lookback: 365, days: 400 },
];

export const DEFAULT_TIMEFRAME_ID = '1M';

type Props = {
  candles: Candle[];
  news: NewsItem[];
  timeframe: TimeframePreset;
  onTimeframeChange: (tf: TimeframePreset) => void;
  isLoading?: boolean;
};

function toTime(isoStr: string, intraday: boolean): Time {
  if (intraday) {
    return Math.floor(new Date(isoStr).getTime() / 1000) as Time;
  }
  return isoStr.slice(0, 10) as Time;
}

export default function CandlestickChart({
  candles,
  news,
  timeframe,
  onTimeframeChange,
  isLoading,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<'Candlestick'> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<'Histogram'> | null>(null);
  const [hoveredNews, setHoveredNews] = useState<{
    items: NewsItem[];
    x: number;
    y: number;
  } | null>(null);

  const isIntraday = timeframe.interval !== 'day';

  // Create chart once on mount
  useEffect(() => {
    if (!containerRef.current) return;

    const chart = createChart(containerRef.current, {
      layout: {
        background: { type: ColorType.Solid, color: '#1a1a1e' },
        textColor: '#888',
      },
      grid: {
        vertLines: { color: '#2a2a2e' },
        horzLines: { color: '#2a2a2e' },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: '#333' },
      timeScale: {
        borderColor: '#333',
        timeVisible: true,
        secondsVisible: false,
      },
      width: containerRef.current.clientWidth,
      height: 340,
    });

    const candleSeries = chart.addCandlestickSeries({
      upColor: '#22c55e',
      downColor: '#ef4444',
      borderUpColor: '#22c55e',
      borderDownColor: '#ef4444',
      wickUpColor: '#22c55e',
      wickDownColor: '#ef4444',
    });

    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: 'volume' },
      priceScaleId: 'volume',
    });
    chart.priceScale('volume').applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },
    });

    chartRef.current = chart;
    candleSeriesRef.current = candleSeries;
    volumeSeriesRef.current = volumeSeries;

    const ro = new ResizeObserver((entries) => {
      const { width } = entries[0].contentRect;
      chart.applyOptions({ width });
    });
    ro.observe(containerRef.current);

    return () => {
      ro.disconnect();
      chart.remove();
      chartRef.current = null;
      candleSeriesRef.current = null;
      volumeSeriesRef.current = null;
    };
  }, []);

  // Update timeScale when switching intraday <-> daily
  useEffect(() => {
    chartRef.current?.timeScale().applyOptions({
      timeVisible: isIntraday,
    });
  }, [isIntraday]);

  // Update candle + volume data
  useEffect(() => {
    if (!candleSeriesRef.current || !volumeSeriesRef.current) return;

    const candleData: CandlestickData[] = candles.map((c) => ({
      time: toTime(c.t, isIntraday),
      open: c.o,
      high: c.h,
      low: c.l,
      close: c.c,
    }));

    const volumeData: HistogramData[] = candles.map((c) => ({
      time: toTime(c.t, isIntraday),
      value: c.v,
      color: c.c >= c.o ? 'rgba(34,197,94,0.3)' : 'rgba(239,68,68,0.3)',
    }));

    candleSeriesRef.current.setData(candleData);
    volumeSeriesRef.current.setData(volumeData);
    chartRef.current?.timeScale().fitContent();
  }, [candles, isIntraday]);

  // Build news markers
  const newsMarkers = useMemo(() => {
    if (candles.length === 0) return [];

    const firstT = new Date(candles[0].t).getTime();
    const lastT = new Date(candles[candles.length - 1].t).getTime();

    // Group news by their time key (day string or unix second)
    const byTime = new Map<string | number, NewsItem[]>();

    for (const item of news) {
      const fetchedAt = (item.headline as Record<string, unknown>)?.fetched_at;
      if (typeof fetchedAt !== 'string') continue;
      const t = new Date(fetchedAt).getTime();
      if (t < firstT || t > lastT + 86400000) continue;

      const key = isIntraday
        ? Math.floor(t / 1000)
        : fetchedAt.slice(0, 10);
      const arr = byTime.get(key) ?? [];
      arr.push(item);
      byTime.set(key, arr);
    }

    const markers: SeriesMarker<Time>[] = [];
    for (const [key, items] of byTime) {
      const title =
        items.length === 1
          ? truncate(String((items[0].headline as Record<string, unknown>).title ?? ''), 24)
          : `${items.length} articles`;
      markers.push({
        time: key as Time,
        position: 'aboveBar',
        color: '#60a5fa',
        shape: 'arrowDown',
        text: title,
      });
    }

    return markers.sort((a, b) => {
      const at = typeof a.time === 'number' ? a.time : new Date(a.time as string).getTime() / 1000;
      const bt = typeof b.time === 'number' ? b.time : new Date(b.time as string).getTime() / 1000;
      return at - bt;
    });
  }, [candles, news, isIntraday]);

  // Apply markers to series
  useEffect(() => {
    if (!candleSeriesRef.current) return;
    candleSeriesRef.current.setMarkers(newsMarkers);
  }, [newsMarkers]);

  // Build a lookup map for crosshair -> news tooltip
  const newsTimeMap = useMemo(() => {
    const map = new Map<string | number, NewsItem[]>();
    if (candles.length === 0) return map;

    const firstT = new Date(candles[0].t).getTime();
    const lastT = new Date(candles[candles.length - 1].t).getTime();

    for (const item of news) {
      const fetchedAt = (item.headline as Record<string, unknown>)?.fetched_at;
      if (typeof fetchedAt !== 'string') continue;
      const t = new Date(fetchedAt).getTime();
      if (t < firstT || t > lastT + 86400000) continue;

      const key = isIntraday
        ? Math.floor(t / 1000)
        : fetchedAt.slice(0, 10);
      const arr = map.get(key) ?? [];
      arr.push(item);
      map.set(key, arr);
    }
    return map;
  }, [candles, news, isIntraday]);

  // Crosshair subscription for news tooltip
  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;

    const handler = (param: {
      time?: Time;
      point?: { x: number; y: number };
    }) => {
      if (!param.time || !param.point) {
        setHoveredNews(null);
        return;
      }
      const key = param.time as string | number;
      const items = newsTimeMap.get(key);
      if (items && items.length > 0) {
        setHoveredNews({ items, x: param.point.x, y: param.point.y });
      } else {
        setHoveredNews(null);
      }
    };

    chart.subscribeCrosshairMove(handler);
    return () => chart.unsubscribeCrosshairMove(handler);
  }, [newsTimeMap]);

  if (candles.length === 0 && !isLoading) {
    return (
      <div className="space-y-2">
        <TimeframeTabs current={timeframe} onChange={onTimeframeChange} loading={isLoading} />
        <p className="text-muted text-xs">No candle data.</p>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <TimeframeTabs current={timeframe} onChange={onTimeframeChange} loading={isLoading} />
      <div className="relative">
        <div ref={containerRef} className="w-full" />
        {hoveredNews && (
          <div
            className="absolute z-10 bg-surface border border-border rounded-lg p-2.5 text-xs max-w-xs shadow-lg pointer-events-none"
            style={{
              left: Math.min(
                hoveredNews.x + 12,
                (containerRef.current?.clientWidth ?? 400) - 220,
              ),
              top: Math.max(hoveredNews.y - 70, 4),
            }}
          >
            {hoveredNews.items.map((item, i) => {
              const hl = item.headline as Record<string, unknown>;
              return (
                <div key={i} className={i > 0 ? 'mt-2 pt-2 border-t border-border/40' : ''}>
                  <div className="text-white font-medium leading-tight">
                    {String(hl.title ?? '')}
                  </div>
                  <div className="text-muted mt-0.5 flex items-center gap-2">
                    {typeof hl.source === 'string' && <span>{hl.source}</span>}
                    {typeof hl.fetched_at === 'string' && (
                      <span>
                        {new Date(hl.fetched_at).toLocaleString('en-IN', {
                          timeZone: 'Asia/Kolkata',
                          hour: '2-digit',
                          minute: '2-digit',
                          day: 'numeric',
                          month: 'short',
                        })}
                      </span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

function TimeframeTabs({
  current,
  onChange,
  loading,
}: {
  current: TimeframePreset;
  onChange: (tf: TimeframePreset) => void;
  loading?: boolean;
}) {
  return (
    <div className="flex items-center gap-1">
      {TIMEFRAMES.map((tf) => (
        <button
          key={tf.id}
          onClick={() => onChange(tf)}
          className={`px-2.5 py-1 text-xs rounded font-medium transition-colors ${
            tf.id === current.id
              ? 'bg-accent text-white'
              : 'text-muted hover:text-white hover:bg-surface-lighter'
          }`}
        >
          {tf.label}
        </button>
      ))}
      {loading && (
        <span className="ml-2 text-[10px] text-muted animate-pulse">Loading...</span>
      )}
    </div>
  );
}

function truncate(str: string, len: number): string {
  return str.length > len ? str.slice(0, len - 1) + '\u2026' : str;
}
