"use client";

import { useEffect, useId, useRef, useState, type PointerEvent } from "react";
import { apiTimestamp, money } from "@/lib/format";
import { createInterruptibleSpring, type SpringDriver } from "@/lib/spring";
import { LiquidGlassLayers } from "@/components/motion/liquid-glass";
import type { PriceTrendPoint } from "@/lib/types";
import { linePath } from "./price-history";

const DAY = 86_400_000;
const shortDate = new Intl.DateTimeFormat("zh-CN", { month: "numeric", day: "numeric", timeZone: "UTC" });

/** The history service buckets observations by UTC calendar day. */
export function trendWindow(points: PriceTrendPoint[], days: number, now = Date.now()) {
  const end = (Math.floor(now / DAY) + 1) * DAY;
  const start = end - days * DAY;
  const observations = points.flatMap((point) => {
    const time = Math.floor(apiTimestamp(point.bucket_at) / DAY) * DAY;
    if (!(time >= start && time < end)) return [];
    const price = Number(point.trusted_lowest_price);
    return [{
      time,
      observed: true,
      price: Number.isFinite(price) && price > 0 ? price : null,
      currency: point.price_currency,
    }];
  }).sort((a, b) => a.time - b.time);
  const series: typeof observations = [];
  for (const point of observations) {
    const prev = series.at(-1);
    // Missing calendar days are gaps too, even when the API omits the buckets.
    if (prev) {
      for (let time = prev.time + DAY; time < point.time; time += DAY) {
        series.push({ time, observed: false, price: null, currency: point.currency });
      }
    }
    series.push(point);
  }
  return series;
}

export function TrendChart({ points, days }: { points: PriceTrendPoint[]; days: number }) {
  const id = useId();
  const [selected, select] = useState<number | null>(null);
  const [hovered, hover] = useState<number | null>(null);
  const [now] = useState(Date.now);
  const series = trendWindow(points, days, now);
  const prices = series.flatMap(({ price }) => price === null ? [] : [price]);
  const hasChart = prices.length >= 2;

  const low = hasChart ? Math.min(...prices) : 0;
  const high = hasChart ? Math.max(...prices) : 0;
  const padding = (high - low) * .14 || high * .05;
  const floor = Math.max(low - padding, 0);
  const ceiling = high + padding || 1;
  const start = series[0]?.time ?? 0;
  const duration = (series[series.length - 1]?.time ?? start) - start || DAY;
  const x = series.map(({ time }) => (time - start) * 100 / duration);
  const last = Math.max(0, series.length - 1);
  const selectedIndex = series.findIndex(point => point.time === (hovered ?? selected));
  const active = selectedIndex < 0 ? last : selectedIndex;
  const current = series[active];

  const targetX = x[active] ?? 100;
  const targetY = current && current.price !== null ? ((ceiling - current.price) / (ceiling - floor)) * 100 : 50;

  const [springPos, setSpringPos] = useState<{ x: number; y: number }>({ x: targetX, y: targetY });
  const xSpringRef = useRef<SpringDriver | null>(null);
  const ySpringRef = useRef<SpringDriver | null>(null);
  const wasScrubbingRef = useRef(false);

  useEffect(() => {
    const sx = createInterruptibleSpring(targetX, (val) => {
      setSpringPos((prev) => (prev.x === val ? prev : { ...prev, x: val }));
    }, { speed: 74, precision: 0.04 });
    const sy = createInterruptibleSpring(targetY, (val) => {
      setSpringPos((prev) => (prev.y === val ? prev : { ...prev, y: val }));
    }, { speed: 74, precision: 0.04 });
    xSpringRef.current = sx;
    ySpringRef.current = sy;
    return () => {
      sx.destroy();
      sy.destroy();
      xSpringRef.current = null;
      ySpringRef.current = null;
    };
    // Initialize springs once per chart instance; targets update in the effect below.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const scrubbing = selectedIndex >= 0;
    if (!wasScrubbingRef.current && scrubbing) {
      xSpringRef.current?.snap(targetX);
      ySpringRef.current?.snap(targetY);
    } else {
      xSpringRef.current?.setTarget(targetX);
      ySpringRef.current?.setTarget(targetY);
    }
    wasScrubbingRef.current = scrubbing;
  }, [targetX, targetY, selectedIndex]);

  if (!hasChart || !current) {
    return <p className="trend-message">近 {days} 天的有货价格记录不足，暂时无法绘制走势。</p>;
  }

  const values = series.map(point => point.price);
  const line = linePath(values, x, floor, ceiling, 100);
  const areas = linePath(values, x, floor, ceiling, 100, true);
  const label = shortDate.format(current.time) + " · " + (current.observed ? money(current.price, current.currency) : "暂无采集记录");
  const ticks = [0];
  if (last >= 4) ticks.push(Math.round(last / 2));
  ticks.push(last);
  const delta = prices.at(-1)! - prices[0];
  let direction = "flat";
  let summary = "首尾持平";
  if (selectedIndex >= 0 || current.price === null) {
    direction = "reading";
    summary = label;
  } else if (delta !== 0) {
    direction = delta < 0 ? "down" : "up";
    const firstDate = shortDate.format(series.find(point => point.price !== null)!.time);
    summary = `较 ${firstDate} ${delta < 0 ? "下降" : "上涨"} ${money(Math.abs(delta), current.currency)}`;
  }

  function inspect(event: PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const position = (event.clientX - box.left) / box.width * 100;
    const nearest = x.reduce((closest, v, i) => Math.abs(v - position) < Math.abs(x[closest] - position) ? i : closest, 0);
    hover(series[nearest].time);
  }

  const clampedTooltipX = Math.max(15, Math.min(85, springPos.x));

  return (
    <figure className="trend-chart">
      <figcaption>
        <span>有货观测价走势</span>
        <span data-direction={direction}>{summary}</span>
      </figcaption>
      <div className="trend-plot" role="slider" aria-label={`按日期查看有货观测价，最低 ${money(low, current.currency)}，最高 ${money(high, current.currency)}`} tabIndex={0}
        aria-valuemin={0} aria-valuemax={last} aria-valuenow={active} aria-valuetext={label}
        onPointerDown={inspect} onPointerMove={inspect}
        onPointerLeave={() => hover(null)}
        onPointerCancel={() => hover(null)}
        onPointerUp={event => {
          if (event.pointerType === "mouse") return;
          select(hovered);
          hover(null);
        }}
        onFocus={event => { if (event.target.matches(":focus-visible")) select(previous => previous ?? series[last].time); }}
        onBlur={() => { select(null); hover(null); }}
        onKeyDown={event => {
          switch (event.key) {
            case "ArrowLeft": case "ArrowDown": select(series[Math.max(0, active - 1)].time); break;
            case "ArrowRight": case "ArrowUp": select(series[Math.min(last, active + 1)].time); break;
            case "Home": select(series[0].time); break;
            case "End": select(series[last].time); break;
            case "Escape": select(null); break;
            default: return;
          }
          hover(null);
          event.preventDefault();
        }}>
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <defs>
            <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor="currentColor" stopOpacity=".23" />
              <stop offset="100%" stopColor="currentColor" stopOpacity=".015" />
            </linearGradient>
          </defs>
          {[0, 50, 100].map(y => <line key={y} x1="0" x2="100" y1={y} y2={y} stroke="var(--line)" strokeDasharray="3 4" vectorEffect="non-scaling-stroke" />)}
          <path d={areas} fill={`url(#${id})`} />
          <path d={line} fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
        </svg>
        {selectedIndex >= 0 && (
          <>
            <span className="trend-cursor" style={{ left: `${springPos.x}%` }} />
            <span className="trend-tooltip" style={{ left: `${clampedTooltipX}%` }} aria-hidden="true">
              <LiquidGlassLayers variant="compact" cornerRadius={999} displacementScale={0} interactive={false} />
              <span>{label}</span>
            </span>
          </>
        )}
        {series.map(({ time, price }, i) => price !== null && (i === active || series.length < 10 ||
          ((series[i - 1]?.price ?? null) === null && (series[i + 1]?.price ?? null) === null)) ? (
          <span
            key={time}
            className="trend-dot"
            data-active={i === active}
            style={{
              left: `${i === active && selectedIndex >= 0 ? springPos.x : x[i]}%`,
              top: `${i === active && selectedIndex >= 0 ? springPos.y : ((ceiling - price) / (ceiling - floor)) * 100}%`,
            }}
          />
        ) : null)}
      </div>
      <div className="trend-dates" aria-hidden="true">
        {ticks.map(i => <span key={i} style={{ left: x[i] + "%" }}>{shortDate.format(series[i].time)}</span>)}
      </div>
    </figure>
  );
}
