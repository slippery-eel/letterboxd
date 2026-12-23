import { useMemo, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { Link, useNavigate } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { api, type Overview, type SummaryRow } from "../lib/api";
import { rating as fmtRating, signed } from "../lib/format";
import { DiffBadge, Spinner } from "../components/ui";
import {
  ChartCard,
  DataTable,
  LegendItem,
  TipRow,
  TipTitle,
  Tooltip,
  VIZ,
  colPath,
  hbarPath,
  niceTicks,
  useWidth,
  type Tip,
} from "../components/charts";

const half = (r: number) => (r % 1 ? r.toFixed(1) : String(r));
const decadeLabel = (d: number, short: boolean) => (short ? `’${String(d).slice(2)}s` : `${d}s`);
/** Activate a focusable SVG mark with Enter/Space, like a button. */
const onActivate = (fn: () => void) => (e: KeyboardEvent) => {
  if (e.key === "Enter" || e.key === " ") {
    e.preventDefault();
    fn();
  }
};

export function OverviewPage() {
  const { data: o, isLoading } = useQuery({ queryKey: ["overview"], queryFn: api.overview });

  if (isLoading || !o)
    return (
      <div className="grid min-h-[60vh] place-items-center text-fog-500">
        <Spinner />
      </div>
    );

  return (
    <div className="mx-auto max-w-[1240px] px-6 pt-16 pb-24 lg:px-12">
      <Hero o={o} />
      {o.rated.count === 0 ? (
        <div className="surface mt-12 p-10 text-center text-fog-400">
          Nothing rated yet. Sync your Letterboxd export from the sidebar and the charts fill in.
        </div>
      ) : (
        <div className="mt-14 grid items-start gap-5 xl:grid-cols-5">
          <VsCrowd o={o} className="xl:col-span-3" />
          <Distribution o={o} className="xl:col-span-2" />
          <Genres rows={o.genres} className="xl:col-span-3" />
          <Directors rows={o.directors} className="xl:col-span-2" />
          <Decades rows={o.decades} className="xl:col-span-5" />
        </div>
      )}
    </div>
  );
}

// ── Headline ────────────────────────────────────────────────────────────────

function Hero({ o }: { o: Overview }) {
  const tiles = [
    { label: "Films rated", value: o.rated.count.toLocaleString(), note: `your average ★ ${fmtRating(o.rated.my_avg)}` },
    {
      label: "You vs the crowd",
      value: signed(o.rated.avg_diff),
      note: `stars, on average (crowd ★ ${fmtRating(o.rated.community_avg)})`,
    },
    { label: "Liked", value: o.liked.toLocaleString(), note: `of ${o.watched.count.toLocaleString()} watched` },
    { label: "On the watchlist", value: o.watchlist.count.toLocaleString(), note: `about ${o.watchlist.hours.toLocaleString()} hours` },
  ];
  return (
    <header>
      <p className="eyebrow">Overview</p>
      <h1 className="display mt-4 text-6xl leading-[0.95] text-fog-50 md:text-7xl">A life in the dark</h1>
      <div className="mt-10 flex flex-wrap items-end gap-x-6 gap-y-2">
        <p className="text-[64px] font-semibold leading-none tracking-[-0.03em] text-fog-50 md:text-[84px]">
          {(o.watched.runtime_known ? o.watched.hours : o.watched.count).toLocaleString()}
        </p>
        {o.watched.runtime_known ? (
          <p className="pb-2 text-[15px] leading-snug text-fog-400">
            hours in front of a screen
            <br />
            <span className="text-fog-500">
              across {o.watched.count.toLocaleString()} films watched
              {o.watched.runtime_known < o.watched.count && ` (runtime known for ${o.watched.runtime_known.toLocaleString()})`}
            </span>
          </p>
        ) : (
          <p className="pb-2 text-[15px] leading-snug text-fog-400">
            films watched
            <br />
            <span className="text-fog-500">Fetch film details in the sidebar to count the hours.</span>
          </p>
        )}
      </div>
      <dl className="mt-10 grid grid-cols-2 gap-px overflow-hidden rounded-2xl border border-white/[0.06] bg-white/[0.06] md:grid-cols-4">
        {tiles.map((t) => (
          <div key={t.label} className="bg-ink-900 px-5 py-5">
            <dt className="text-[12px] text-fog-500">{t.label}</dt>
            <dd className="mt-2 text-[32px] font-semibold leading-none tracking-[-0.02em] text-fog-50">{t.value}</dd>
            <dd className="mt-2 text-[12px] text-fog-500">{t.note}</dd>
          </div>
        ))}
      </dl>
    </header>
  );
}

// ── You vs the crowd: one dot per rated film ────────────────────────────────

const BAND = 0.25; // within ±¼★ counts as "about the same"
type Point = Overview["scatter"][number];
const tone = (p: Point) => (p.rating - p.avg_rating > BAND ? VIZ.gold : p.rating - p.avg_rating < -BAND ? VIZ.frost : VIZ.crowd);
/** Deterministic vertical jitter so films sharing a rating don't sit on one line. */
function jitter(id: string) {
  let h = 2166136261;
  for (let i = 0; i < id.length; i++) h = Math.imul(h ^ id.charCodeAt(i), 16777619);
  return ((h >>> 0) / 4294967295 - 0.5) * 0.34;
}

function VsCrowd({ o, className }: { o: Overview; className?: string }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const nav = useNavigate();
  const [hover, setHover] = useState<number | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const pts = o.scatter;

  const H = Math.round(Math.min(Math.max(w * 0.62, 300), 420));
  const m = { l: 34, r: 14, t: 26, b: 38 };
  const xLo = Math.min(Math.floor(Math.min(...pts.map((p) => p.avg_rating)) * 2) / 2, 2);
  const x = (v: number) => m.l + ((v - xLo) / (5 - xLo)) * (w - m.l - m.r);
  const y = (v: number) => m.t + ((5.3 - v) / 5.1) * (H - m.t - m.b);

  const placed = useMemo(
    () => pts.map((p) => ({ p, cx: x(p.avg_rating), cy: y(p.rating + jitter(p.id)), c: tone(p) })),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [pts, w, H],
  );
  const counts = useMemo(() => {
    const c = { up: 0, same: 0, down: 0 };
    for (const p of pts) c[p.rating - p.avg_rating > BAND ? "up" : p.rating - p.avg_rating < -BAND ? "down" : "same"]++;
    return c;
  }, [pts]);

  // Label the two strongest disagreements each way, skipping one that would crowd its neighbour.
  const labelled = useMemo(() => {
    const byDiff = [...placed].sort((a, b) => b.p.rating - b.p.avg_rating - (a.p.rating - a.p.avg_rating));
    const picks = [...byDiff.slice(0, 2), ...byDiff.slice(-2).reverse()];
    const out: typeof placed = [];
    for (const q of picks) if (!out.some((o2) => Math.abs(o2.cy - q.cy) < 16 && Math.abs(o2.cx - q.cx) < 150)) out.push(q);
    return out;
  }, [placed]);

  const onMove = (e: PointerEvent<SVGSVGElement>) => {
    const r = svgRef.current!.getBoundingClientRect();
    const px = e.clientX - r.left;
    const py = e.clientY - r.top;
    let best = -1;
    let bd = 24 * 24;
    placed.forEach((q, i) => {
      const d = (q.cx - px) ** 2 + (q.cy - py) ** 2;
      if (d < bd) [bd, best] = [d, i];
    });
    setHover(best < 0 ? null : best);
  };

  const h = hover != null ? placed[hover] : null;
  const tip: Tip = h && {
    x: h.cx,
    y: h.cy,
    body: (
      <>
        <TipTitle>
          {h.p.title} {h.p.year && <span className="text-fog-500">({h.p.year})</span>}
        </TipTitle>
        <TipRow color={h.c} value={`★ ${half(h.p.rating)}`} label="you" />
        <TipRow color={VIZ.crowd} value={`★ ${h.p.avg_rating.toFixed(2)}`} label="crowd" />
      </>
    ),
  };
  const xTicks = [1, 1.5, 2, 2.5, 3, 3.5, 4, 4.5, 5].filter((t) => t >= xLo);

  return (
    <ChartCard
      className={className}
      title="You vs the crowd"
      subtitle="Every film you've rated, your stars against the Letterboxd average. Dots are spread a little within each star row so they don't stack. Click one to open it."
      legend={
        <>
          <LegendItem shape="dot" color={VIZ.gold}>You rated it higher · {counts.up}</LegendItem>
          <LegendItem shape="dot" color={VIZ.crowd}>Within ¼★ · {counts.same}</LegendItem>
          <LegendItem shape="dot" color={VIZ.frost}>You rated it lower · {counts.down}</LegendItem>
        </>
      }
      table={
        <DataTable
          rows={[...pts].sort((a, b) => b.rating - b.avg_rating - (a.rating - a.avg_rating))}
          rowKey={(r) => r.id}
          columns={[
            { label: "Film", render: (r) => <Link to={`/library?film=${r.id}`} className="hover:text-fog-50">{r.title}</Link> },
            { label: "Year", render: (r) => r.year ?? "—", align: "right" },
            { label: "You", render: (r) => half(r.rating), align: "right" },
            { label: "Crowd", render: (r) => r.avg_rating.toFixed(2), align: "right" },
            { label: "Diff", render: (r) => <DiffBadge diff={r.rating - r.avg_rating} />, align: "right" },
          ]}
        />
      }
    >
      <div ref={ref} className="relative">
        {w > 0 && (
          <svg
            ref={svgRef}
            width={w}
            height={H}
            className={hover != null ? "cursor-pointer" : undefined}
            onPointerMove={onMove}
            onPointerLeave={() => setHover(null)}
            onClick={() => h && nav(`/library?film=${h.p.id}`)}
            role="img"
            aria-label={`Scatter of ${pts.length} rated films: ${counts.up} rated above the crowd, ${counts.same} about the same, ${counts.down} below. Switch to the table view for the values.`}
          >
            {[1, 2, 3, 4, 5].map((t) => (
              <g key={t}>
                <line x1={m.l} x2={w - m.r} y1={y(t)} y2={y(t)} stroke={VIZ.grid} />
                <text x={m.l - 10} y={y(t)} dy="0.32em" textAnchor="end" className="num fill-fog-500 text-[11px]">{t}</text>
              </g>
            ))}
            {xTicks.map((t) => (
              <g key={t}>
                {t % 1 === 0 && <line x1={x(t)} x2={x(t)} y1={m.t} y2={H - m.b} stroke={VIZ.grid} />}
                <text x={x(t)} y={H - m.b + 18} textAnchor="middle" className="num fill-fog-500 text-[11px]">{half(t)}</text>
              </g>
            ))}
            <text x={w - m.r} y={H - 4} textAnchor="end" className="fill-fog-500 text-[11px]">Crowd average →</text>
            <text x={0} y={10} className="fill-fog-500 text-[11px]">↑ Your rating</text>
            {/* Reference: where your rating equals the crowd's */}
            <line x1={x(Math.max(xLo, 0.5))} y1={y(Math.max(xLo, 0.5))} x2={x(5)} y2={y(5)} stroke={VIZ.ref} strokeWidth={1.5} strokeDasharray="6 4" />
            <text
              x={x(xLo) + 6}
              y={y(xLo) - 8}
              className="fill-fog-400 text-[11px]"
              transform={`rotate(${(Math.atan2(y(5) - y(xLo), x(5) - x(xLo)) * 180) / Math.PI} ${x(xLo) + 6} ${y(xLo) - 8})`}
            >
              same as the crowd
            </text>
            <g className="viz-fade">
              {placed.map((q, i) => (
                <circle key={q.p.id} cx={q.cx} cy={q.cy} r={4} fill={q.c} stroke={VIZ.surface} strokeWidth={1.5} opacity={hover == null || hover === i ? 0.92 : 0.55} />
              ))}
            </g>
            {labelled.map((q) => {
              const right = q.cx < w / 2;
              return (
                <text
                  key={q.p.id}
                  x={q.cx + (right ? 9 : -9)}
                  y={q.cy}
                  dy="0.32em"
                  textAnchor={right ? "start" : "end"}
                  className="pointer-events-none fill-fog-300 text-[11px]"
                  style={{ paintOrder: "stroke", stroke: "var(--color-ink-900)", strokeWidth: 4, strokeLinejoin: "round" }}
                >
                  {q.p.title.length > 24 ? q.p.title.slice(0, 23) + "…" : q.p.title}
                </text>
              );
            })}
            {h && <circle cx={h.cx} cy={h.cy} r={6.5} fill={h.c} stroke={VIZ.surface} strokeWidth={2} className="pointer-events-none" />}
          </svg>
        )}
        <Tooltip tip={tip} width={w} />
      </div>
    </ChartCard>
  );
}

// ── Rating distribution: you vs the crowd's averages ────────────────────────

function Distribution({ o, className }: { o: Overview; className?: string }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const d = o.rating_distribution;
  const H = 300;
  const m = { l: 34, r: 4, t: 22, b: 28 };
  const max = Math.max(...d.flatMap((b) => [b.mine, b.crowd]), 1);
  const ticks = niceTicks(max, 4);
  const top = ticks[ticks.length - 1];
  const band = (w - m.l - m.r) / d.length;
  const bw = Math.max(Math.min(24, (band - 8) / 2 - 1), 3);
  const y = (v: number) => m.t + (1 - v / top) * (H - m.t - m.b);
  const base = H - m.b;
  const peak = (k: "mine" | "crowd") => d.reduce((a, b, i) => (b[k] > d[a][k] ? i : a), 0);
  const [pm, pc] = [peak("mine"), peak("crowd")];

  const hb = hover != null ? d[hover] : null;
  const tip: Tip = hb && {
    x: m.l + band * (hover! + 0.5),
    y: y(Math.max(hb.mine, hb.crowd)),
    body: (
      <>
        <TipTitle>★ {half(hb.rating)}</TipTitle>
        <TipRow color={VIZ.gold} value={hb.mine} label="films you gave this" />
        <TipRow color={VIZ.crowd} value={hb.crowd} label="with a crowd average near it" />
      </>
    ),
  };

  return (
    <ChartCard
      className={className}
      title="How you rate"
      subtitle="How often you give each rating, against the crowd's average for the same films (rounded to the nearest ½)."
      legend={
        <>
          <LegendItem color={VIZ.gold}>You</LegendItem>
          <LegendItem color={VIZ.crowd}>Crowd average</LegendItem>
        </>
      }
      table={
        <DataTable
          rows={d}
          rowKey={(r) => String(r.rating)}
          columns={[
            { label: "Rating", render: (r) => `★ ${half(r.rating)}` },
            { label: "You", render: (r) => r.mine, align: "right" },
            { label: "Crowd avg", render: (r) => r.crowd, align: "right" },
          ]}
        />
      }
    >
      <div ref={ref} className="relative">
        {w > 0 && (
          <svg width={w} height={H} onPointerLeave={() => setHover(null)}>
            {ticks.map((t) => (
              <g key={t}>
                <line x1={m.l} x2={w - m.r} y1={y(t)} y2={y(t)} stroke={t === 0 ? VIZ.axis : VIZ.grid} />
                <text x={m.l - 8} y={y(t)} dy="0.32em" textAnchor="end" className="num fill-fog-500 text-[11px]">{t}</text>
              </g>
            ))}
            {d.map((b, i) => {
              const cx = m.l + band * (i + 0.5);
              const showX = band >= 30 || b.rating % 1 === 0;
              return (
                <g
                  key={b.rating}
                  className="viz-hit"
                  tabIndex={0}
                  role="img"
                  aria-label={`${half(b.rating)} stars: you ${b.mine}, crowd average ${b.crowd}`}
                  onPointerEnter={() => setHover(i)}
                  onFocus={() => setHover(i)}
                  onBlur={() => setHover(null)}
                  style={{ filter: hover === i ? "brightness(1.25)" : undefined }}
                >
                  <rect x={cx - band / 2} y={m.t} width={band} height={H - m.t - m.b} fill="transparent" />
                  <path d={colPath(cx - bw - 1, y(b.mine), bw, base - y(b.mine))} fill={VIZ.gold} className="viz-grow-y" style={{ animationDelay: `${i * 35}ms` }} />
                  <path d={colPath(cx + 1, y(b.crowd), bw, base - y(b.crowd))} fill={VIZ.crowd} className="viz-grow-y" style={{ animationDelay: `${i * 35 + 60}ms` }} />
                  {showX && (
                    <text x={cx} y={H - 8} textAnchor="middle" className="num fill-fog-500 text-[11px]">{half(b.rating)}</text>
                  )}
                </g>
              );
            })}
            {/* Name each series once, over its tallest column, pointing outwards */}
            <text x={m.l + band * (pm + 0.5) - 1} y={y(d[pm].mine) - 7} textAnchor={pm === pc ? "end" : "middle"} className="pointer-events-none fill-fog-300 text-[11px]">You</text>
            <text x={m.l + band * (pc + 0.5) + 1} y={y(d[pc].crowd) - 7} textAnchor={pm === pc ? "start" : "middle"} className="pointer-events-none fill-fog-400 text-[11px]">Crowd</text>
          </svg>
        )}
        <Tooltip tip={tip} width={w} />
      </div>
    </ChartCard>
  );
}

// ── Genres: diverging bars of your average minus the crowd's ────────────────

function Genres({ rows, className }: { rows: SummaryRow[]; className?: string }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const nav = useNavigate();
  const [hover, setHover] = useState<number | null>(null);
  const data = useMemo(() => rows.filter((r) => r.diff != null).sort((a, b) => b.diff! - a.diff!), [rows]);
  const rowH = 28;
  const barH = 14;
  const labelW = Math.min(132, w * 0.3);
  const H = data.length * rowH + 26;
  const maxAbs = Math.max(Math.ceil(Math.max(...data.map((r) => Math.abs(r.diff!)), 0.2) * 10) / 10, 0.2);
  const pad = 46; // room for value labels at either end
  const x0 = labelW + pad + (w - labelW - 2 * pad) / 2;
  const half_ = (w - labelW - 2 * pad) / 2;
  const sx = (v: number) => (v / maxAbs) * half_;

  const hr = hover != null ? data[hover] : null;
  const tip: Tip = hr && {
    x: x0 + sx(hr.diff!),
    y: 26 + hover! * rowH + 4,
    body: (
      <>
        <TipTitle>{hr.label}</TipTitle>
        <TipRow color={hr.diff! >= 0 ? VIZ.gold : VIZ.frost} value={signed(hr.diff)} label="vs the crowd" />
        <TipRow value={`★ ${fmtRating(hr.my_avg)}`} label={`you · crowd ★ ${fmtRating(hr.community_avg)}`} />
        <TipRow value={hr.film_count} label="films rated" />
      </>
    ),
  };

  return (
    <ChartCard
      className={className}
      title="Genres you rate against the grain"
      subtitle="Your average rating minus the crowd's, per genre with 8 or more rated films. Click a genre to see its films."
      legend={
        <>
          <LegendItem color={VIZ.gold}>You rate it higher</LegendItem>
          <LegendItem color={VIZ.frost}>You rate it lower</LegendItem>
        </>
      }
      table={<SummaryTable rows={data} labelHeader="Genre" />}
    >
      <div ref={ref} className="relative">
        {w > 0 && data.length === 0 && <p className="py-8 text-center text-sm text-fog-500">No genre has 8 rated films yet.</p>}
        {w > 0 && data.length > 0 && (
          <svg width={w} height={H} onPointerLeave={() => setHover(null)}>
            <text x={x0 - 8} y={10} textAnchor="end" className="fill-fog-500 text-[11px]">← lower</text>
            <text x={x0 + 8} y={10} className="fill-fog-500 text-[11px]">higher →</text>
            <line x1={x0} x2={x0} y1={18} y2={H} stroke={VIZ.axis} />
            {data.map((r, i) => {
              const yy = 26 + i * rowH;
              const len = sx(r.diff!);
              const pos = r.diff! >= 0;
              const go = () => nav(`/library?genre=${encodeURIComponent(r.label)}`);
              return (
                <g
                  key={r.label}
                  className="viz-hit"
                  tabIndex={0}
                  role="link"
                  aria-label={`${r.label}: ${signed(r.diff)} versus the crowd over ${r.film_count} films`}
                  onPointerEnter={() => setHover(i)}
                  onFocus={() => setHover(i)}
                  onBlur={() => setHover(null)}
                  onClick={go}
                  onKeyDown={onActivate(go)}
                >
                  <rect x={0} y={yy} width={w} height={rowH} rx={6} fill={hover === i ? "rgba(255,255,255,0.035)" : "transparent"} />
                  <text x={labelW - 4} y={yy + rowH / 2} dy="0.32em" textAnchor="end" className={hover === i ? "fill-fog-50 text-[12.5px]" : "fill-fog-300 text-[12.5px]"}>
                    {r.label}
                  </text>
                  <path
                    d={hbarPath(x0 + (pos ? 1 : -1), yy + (rowH - barH) / 2, len, barH)}
                    fill={pos ? VIZ.gold : VIZ.frost}
                    className="viz-grow-x"
                    style={{ transformOrigin: pos ? "left" : "right", animationDelay: `${i * 25}ms` }}
                  />
                  <text
                    x={x0 + len + (pos ? 7 : -7)}
                    y={yy + rowH / 2}
                    dy="0.32em"
                    textAnchor={pos ? "start" : "end"}
                    className="num fill-fog-400 text-[11px]"
                  >
                    {signed(r.diff)}
                  </text>
                </g>
              );
            })}
          </svg>
        )}
        <Tooltip tip={tip} width={w} />
      </div>
    </ChartCard>
  );
}

// ── Directors: who you've rated most ───────────────────────────────────────

function Directors({ rows, className }: { rows: SummaryRow[]; className?: string }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const nav = useNavigate();
  const [hover, setHover] = useState<number | null>(null);
  const rowH = 28;
  const barH = 14;
  const labelW = Math.min(140, w * 0.38);
  const diffW = 52;
  const H = rows.length * rowH + 4;
  const max = Math.max(...rows.map((r) => r.rated_count), 1);
  const sx = (v: number) => (v / max) * (w - labelW - diffW - 34);

  const hr = hover != null ? rows[hover] : null;
  const tip: Tip = hr && {
    x: labelW + 8 + sx(hr.rated_count) / 2,
    y: hover! * rowH + 4,
    body: (
      <>
        <TipTitle>{hr.label}</TipTitle>
        <TipRow color={VIZ.neutral} value={hr.rated_count} label="films rated" />
        <TipRow value={`★ ${fmtRating(hr.my_avg)}`} label={`you · crowd ★ ${fmtRating(hr.community_avg)}`} />
      </>
    ),
  };

  return (
    <ChartCard
      className={className}
      title="Directors you return to"
      subtitle="Most-rated directors, with how far your average sits from the crowd's. Click one to see their films."
      table={<SummaryTable rows={rows} labelHeader="Director" />}
    >
      <div ref={ref} className="relative">
        {w > 0 && (
          <svg width={w} height={H} onPointerLeave={() => setHover(null)}>
            {rows.map((r, i) => {
              const yy = i * rowH;
              const len = sx(r.rated_count);
              const go = () => nav(`/library?director=${encodeURIComponent(r.label)}`);
              return (
                <g
                  key={r.label}
                  className="viz-hit"
                  tabIndex={0}
                  role="link"
                  aria-label={`${r.label}: ${r.rated_count} films rated, ${signed(r.diff)} versus the crowd`}
                  onPointerEnter={() => setHover(i)}
                  onFocus={() => setHover(i)}
                  onBlur={() => setHover(null)}
                  onClick={go}
                  onKeyDown={onActivate(go)}
                >
                  <rect x={0} y={yy} width={w} height={rowH} rx={6} fill={hover === i ? "rgba(255,255,255,0.035)" : "transparent"} />
                  <text x={0} y={yy + rowH / 2} dy="0.32em" className={hover === i ? "fill-fog-50 text-[12.5px]" : "fill-fog-300 text-[12.5px]"}>
                    {r.label.length > 20 ? r.label.slice(0, 19) + "…" : r.label}
                  </text>
                  <path d={hbarPath(labelW, yy + (rowH - barH) / 2, len, barH)} fill={VIZ.neutral} className="viz-grow-x" style={{ transformOrigin: "left", animationDelay: `${i * 30}ms` }} />
                  <text x={labelW + len + 7} y={yy + rowH / 2} dy="0.32em" className="num fill-fog-400 text-[11px]">{r.rated_count}</text>
                  <text
                    x={w - 2}
                    y={yy + rowH / 2}
                    dy="0.32em"
                    textAnchor="end"
                    className={`num text-[11px] ${r.diff == null ? "fill-fog-600" : r.diff >= 0 ? "fill-gold-300" : "fill-frost-300"}`}
                  >
                    {r.diff == null ? "—" : `${r.diff >= 0 ? "▲" : "▼"} ${Math.abs(r.diff).toFixed(2)}`}
                  </text>
                </g>
              );
            })}
          </svg>
        )}
        <Tooltip tip={tip} width={w} />
      </div>
    </ChartCard>
  );
}

// ── Decades: what you've watched, by when it was made ──────────────────────

function Decades({ rows, className }: { rows: SummaryRow<number>[]; className?: string }) {
  const [ref, w] = useWidth<HTMLDivElement>();
  const nav = useNavigate();
  const [hover, setHover] = useState<number | null>(null);
  const data = useMemo(() => [...rows].sort((a, b) => a.label - b.label), [rows]);
  const H = 240;
  const m = { l: 38, r: 4, t: 22, b: 28 };
  const max = Math.max(...data.map((r) => r.film_count), 1);
  const ticks = niceTicks(max, 4);
  const top = ticks[ticks.length - 1];
  const band = (w - m.l - m.r) / Math.max(data.length, 1);
  const bw = Math.min(24, band - 8);
  const y = (v: number) => m.t + (1 - v / top) * (H - m.t - m.b);
  const base = H - m.b;
  const peak = data.reduce((a, r, i) => (r.film_count > data[a].film_count ? i : a), 0);
  const short = band < 46;

  const hr = hover != null ? data[hover] : null;
  const tip: Tip = hr && {
    x: m.l + band * (hover! + 0.5),
    y: y(hr.film_count),
    body: (
      <>
        <TipTitle>{hr.label}s</TipTitle>
        <TipRow color={VIZ.neutral} value={hr.film_count} label="films watched" />
        {hr.rated_count > 0 && <TipRow value={`★ ${fmtRating(hr.my_avg)}`} label={`your average · ${signed(hr.diff)} vs crowd`} />}
      </>
    ),
  };

  return (
    <ChartCard
      className={className}
      title="When your films were made"
      subtitle="Films you've watched, by decade of release. Click a decade to browse it."
      table={<SummaryTable rows={data} labelHeader="Decade" label={(r) => `${r.label}s`} />}
    >
      <div ref={ref} className="relative">
        {w > 0 && (
          <svg width={w} height={H} onPointerLeave={() => setHover(null)}>
            {ticks.map((t) => (
              <g key={t}>
                <line x1={m.l} x2={w - m.r} y1={y(t)} y2={y(t)} stroke={t === 0 ? VIZ.axis : VIZ.grid} />
                <text x={m.l - 8} y={y(t)} dy="0.32em" textAnchor="end" className="num fill-fog-500 text-[11px]">{t}</text>
              </g>
            ))}
            {data.map((r, i) => {
              const cx = m.l + band * (i + 0.5);
              const go = () => nav(`/library?scope=watched&decade=${r.label}`);
              return (
                <g
                  key={r.label}
                  className="viz-hit"
                  tabIndex={0}
                  role="link"
                  aria-label={`${r.label}s: ${r.film_count} films watched`}
                  onPointerEnter={() => setHover(i)}
                  onFocus={() => setHover(i)}
                  onBlur={() => setHover(null)}
                  onClick={go}
                  onKeyDown={onActivate(go)}
                  style={{ filter: hover === i ? "brightness(1.3)" : undefined }}
                >
                  <rect x={cx - band / 2} y={m.t} width={band} height={H - m.t - m.b} fill="transparent" />
                  <path d={colPath(cx - bw / 2, y(r.film_count), bw, base - y(r.film_count))} fill={VIZ.neutral} className="viz-grow-y" style={{ animationDelay: `${i * 30}ms` }} />
                  <text x={cx} y={H - 8} textAnchor="middle" className={hover === i ? "num fill-fog-100 text-[11px]" : "num fill-fog-500 text-[11px]"}>
                    {decadeLabel(r.label, short)}
                  </text>
                  {i === peak && (
                    <text x={cx} y={y(r.film_count) - 7} textAnchor="middle" className="num pointer-events-none fill-fog-300 text-[11px]">{r.film_count}</text>
                  )}
                </g>
              );
            })}
          </svg>
        )}
        <Tooltip tip={tip} width={w} />
      </div>
    </ChartCard>
  );
}

function SummaryTable<L extends string | number>({
  rows,
  labelHeader,
  label = (r) => String(r.label),
}: {
  rows: SummaryRow<L>[];
  labelHeader: string;
  label?: (r: SummaryRow<L>) => string;
}) {
  return (
    <DataTable
      rows={rows}
      rowKey={(r) => String(r.label)}
      columns={[
        { label: labelHeader, render: label },
        { label: "Films", render: (r) => r.film_count, align: "right" },
        { label: "You", render: (r) => fmtRating(r.my_avg), align: "right" },
        { label: "Crowd", render: (r) => fmtRating(r.community_avg), align: "right" },
        { label: "Diff", render: (r) => <DiffBadge diff={r.diff} />, align: "right" },
      ]}
    />
  );
}
