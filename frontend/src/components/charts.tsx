/** Chart primitives: card with chart/table toggle, tooltip, legend, axes helpers, bar paths.
 *  Marks follow the dataviz spec: bars ≤ 24px with a 4px rounded data end (square at the
 *  baseline), hairline grid, 2px surface gaps and rings, tooltips that never gate a value. */
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { BarChart3, Table2 } from "lucide-react";
import clsx from "clsx";

export const VIZ = {
  gold: "var(--color-viz-gold)",
  frost: "var(--color-viz-frost)",
  crowd: "var(--color-viz-crowd)",
  neutral: "var(--color-viz-neutral)",
  surface: "var(--color-ink-900)",
  grid: "rgba(255,255,255,0.055)",
  axis: "rgba(255,255,255,0.16)",
  ref: "var(--color-fog-500)",
  tick: "var(--color-fog-500)",
} as const;

/** Width of an element, kept current with a ResizeObserver. */
export function useWidth<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setW(Math.floor(el.getBoundingClientRect().width));
    const ro = new ResizeObserver(([e]) => setW(Math.floor(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w] as const;
}

/** Clean axis ticks from 0 (or lo) to at least max. */
export function niceTicks(max: number, target = 4, lo = 0): number[] {
  const span = Math.max(max - lo, 1e-9);
  const raw = span / target;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw)!;
  const out: number[] = [];
  for (let v = lo; v <= lo + Math.ceil(span / step) * step + 1e-9; v += step) out.push(+v.toFixed(6));
  return out;
}

/** Column rising from a baseline at y + h; rounded top, square bottom. */
export function colPath(x: number, y: number, w: number, h: number, r = 4) {
  if (h < 0.5) return "";
  r = Math.min(r, w / 2, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

/** Horizontal bar from x0, `len` px long (negative = leftwards); rounded at the data end only. */
export function hbarPath(x0: number, y: number, len: number, h: number, r = 4) {
  const L = Math.abs(len);
  if (L < 0.5) return "";
  r = Math.min(r, h / 2, L);
  if (len > 0) {
    const x1 = x0 + L;
    return `M${x0},${y}H${x1 - r}Q${x1},${y} ${x1},${y + r}V${y + h - r}Q${x1},${y + h} ${x1 - r},${y + h}H${x0}Z`;
  }
  const x1 = x0 - L;
  return `M${x0},${y}H${x1 + r}Q${x1},${y} ${x1},${y + r}V${y + h - r}Q${x1},${y + h} ${x1 + r},${y + h}H${x0}Z`;
}

export type Tip = { x: number; y: number; body: ReactNode } | null;

/** Floating readout, positioned in the chart container's pixel space. */
export function Tooltip({ tip, width }: { tip: Tip; width: number }) {
  if (!tip) return null;
  const below = tip.y < 80;
  return (
    <div
      role="status"
      className={clsx(
        "pointer-events-none absolute z-20 -translate-x-1/2 whitespace-nowrap rounded-lg border border-white/10 bg-ink-800/95 px-3 py-2 text-[12px] shadow-[0_12px_40px_-8px_rgba(0,0,0,0.7)] backdrop-blur",
        below ? "translate-y-4" : "-translate-y-[calc(100%+14px)]",
      )}
      style={{ left: Math.min(Math.max(tip.x, 100), Math.max(width - 100, 100)), top: tip.y }}
    >
      {tip.body}
    </div>
  );
}

export function TipTitle({ children }: { children: ReactNode }) {
  return <p className="mb-1.5 max-w-[260px] truncate text-[12px] font-medium text-fog-200">{children}</p>;
}

/** Tooltip row: short line key, the value strong, the label quiet. */
export function TipRow({ color, value, label }: { color?: string; value: ReactNode; label: ReactNode }) {
  return (
    <div className="flex items-center gap-2 leading-6">
      {color && <span className="h-[2px] w-3 rounded-full" style={{ background: color }} />}
      <span className="num font-semibold text-fog-50">{value}</span>
      <span className="text-fog-400">{label}</span>
    </div>
  );
}

export function LegendItem({ color, shape = "rect", children }: { color: string; shape?: "rect" | "dot"; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-2">
      <span className={clsx("inline-block", shape === "dot" ? "size-2.5 rounded-full" : "h-2.5 w-3.5 rounded-[3px]")} style={{ background: color }} />
      {children}
    </span>
  );
}

/** Card with a title and a chart ⇄ table toggle; the table is the chart's accessible twin. */
export function ChartCard({
  title,
  subtitle,
  legend,
  table,
  children,
  className,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  legend?: ReactNode;
  table: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  const [view, setView] = useState<"chart" | "table">("chart");
  return (
    <section className={clsx("surface relative min-w-0 p-5 md:p-6", className)}>
      <header className="flex items-start justify-between gap-4">
        <div className="min-w-0">
          <h2 className="display text-[28px] leading-none text-fog-50">{title}</h2>
          {subtitle && <p className="mt-2 max-w-prose text-[12.5px] leading-relaxed text-fog-500">{subtitle}</p>}
        </div>
        <div className="flex shrink-0 rounded-full border border-white/[0.07] p-0.5" role="group" aria-label="View">
          {([
            ["chart", BarChart3, "Chart"],
            ["table", Table2, "Table"],
          ] as const).map(([v, Icon, label]) => (
            <button
              key={v}
              type="button"
              aria-pressed={view === v}
              title={label}
              onClick={() => setView(v)}
              className={clsx(
                "grid size-7 place-items-center rounded-full transition-colors",
                view === v ? "bg-white/[0.08] text-fog-50" : "text-fog-500 hover:text-fog-200",
              )}
            >
              <Icon size={14} />
              <span className="sr-only">{label}</span>
            </button>
          ))}
        </div>
      </header>
      {legend && view === "chart" && <div className="mt-4 flex flex-wrap gap-x-5 gap-y-1.5 text-[12px] text-fog-400">{legend}</div>}
      <div className="mt-4">{view === "chart" ? children : <div className="max-h-[440px] overflow-auto pr-1">{table}</div>}</div>
    </section>
  );
}

export interface Column<T> {
  label: string;
  render: (row: T) => ReactNode;
  align?: "left" | "right";
}

export function DataTable<T>({ rows, columns, rowKey }: { rows: T[]; columns: Column<T>[]; rowKey: (r: T) => string }) {
  return (
    <table className="w-full text-[12.5px]">
      <thead className="sticky top-0 bg-ink-900">
        <tr className="border-b border-white/[0.06] text-left text-[11px] uppercase tracking-[0.12em] text-fog-500">
          {columns.map((c) => (
            <th key={c.label} className={clsx("py-2 pr-3 font-medium", c.align === "right" && "text-right")}>
              {c.label}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={rowKey(r)} className="border-b border-white/[0.03] text-fog-300">
            {columns.map((c) => (
              <td key={c.label} className={clsx("py-1.5 pr-3", c.align === "right" && "num text-right tabular-nums")}>
                {c.render(r)}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
