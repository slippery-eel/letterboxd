import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { useWindowVirtualizer } from "@tanstack/react-virtual";
import clsx from "clsx";
import { ArrowDown, ArrowUp, ArrowUpDown, Heart } from "lucide-react";
import type { Film, Scope, SortKey } from "../lib/api";
import { compact, gapTone, rating as fmtRating, runtime } from "../lib/format";
import { DiffBadge, FitBadge, Poster, Stars } from "./ui";

interface ViewProps {
  films: Film[];
  scope: Scope;
  onOpen: (id: string) => void;
}

// ── Poster grid ───────────────────────────────────────────────────────────────

export function PosterGrid({ films, scope, onOpen }: ViewProps) {
  return (
    <div className="grid grid-cols-[repeat(auto-fill,minmax(132px,1fr))] gap-x-5 gap-y-8">
      {films.map((f, i) => (
        <button
          key={f.film_id}
          onClick={() => onOpen(f.id)}
          className="cv-auto group text-left outline-none"
          style={{ animation: `rise 500ms var(--ease-out-expo) both`, animationDelay: `${Math.min(i, 24) * 18}ms` }}
        >
          <div className="relative rounded-xl shadow-poster transition-[transform,box-shadow] duration-300 ease-[var(--ease-out-expo)] group-hover:-translate-y-1.5 group-hover:shadow-lift group-focus-visible:shadow-lift">
            <Poster film={f} className="rounded-xl" sizes="180px" />
            <div className="pointer-events-none absolute inset-0 rounded-xl ring-1 ring-inset ring-white/[0.07]" />
            {/* hover reveal */}
            <div className="absolute inset-0 flex flex-col justify-end rounded-xl bg-gradient-to-t from-ink-950/95 via-ink-950/40 to-transparent p-3 opacity-0 transition-opacity duration-300 group-hover:opacity-100">
              <p className="text-[11px] text-fog-300">
                {[f.directors[0], runtime(f.runtime_min)].filter(Boolean).join(" · ")}
              </p>
              {f.avg_rating != null && (
                <p className="num mt-1 text-[11px] text-fog-400">
                  Crowd <span className="text-fog-100">{fmtRating(f.avg_rating)}</span> · {compact(f.rating_count)}
                </p>
              )}
              {f.rating == null && f.fit?.reasons[0] && (
                <p className="mt-1.5 truncate text-[11px] text-fog-300">
                  <span className={f.fit.reasons[0].effect > 0 ? "text-gold-300" : "text-frost-300"}>{f.fit.reasons[0].effect > 0 ? "▲" : "▼"}</span>{" "}
                  {f.fit.reasons[0].label}
                </p>
              )}
            </div>
            {f.tmdb_type === "tv" && <SeriesTag className="absolute left-2 top-2 bg-ink-950/70 backdrop-blur" />}
            {f.liked && (
              <Heart size={13} className="absolute right-2 top-2 fill-gold-400 text-gold-400 drop-shadow-[0_1px_3px_rgba(0,0,0,0.8)]" />
            )}
          </div>
          <div className="mt-3 px-0.5">
            <p className="truncate text-[13px] font-medium text-fog-100">{f.title}</p>
            <div className="mt-1 flex items-center justify-between gap-2">
              {f.rating == null && f.fit ? (
                <FitBadge fit={f.fit} className="text-[12px]" />
              ) : f.rating == null ? (
                <span className="num text-[12px] text-fog-500">
                  {f.year ?? ""}
                  {f.avg_rating != null && <> · <span className="text-fog-300">★ {fmtRating(f.avg_rating)}</span></>}
                </span>
              ) : (
                <Stars value={f.rating} size={11} className="text-gold-400" />
              )}
              {scope !== "watchlist" ? (
                <DiffBadge diff={f.diff} />
              ) : (
                f.runtime_min != null && <span className="num text-[11px] text-fog-500">{runtime(f.runtime_min)}</span>
              )}
            </div>
          </div>
        </button>
      ))}
    </div>
  );
}

function SeriesTag({ className }: { className?: string }) {
  return (
    <span className={clsx("rounded px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-[0.14em] text-fog-300 ring-1 ring-white/10", className)}>
      Series
    </span>
  );
}

// ── Table ─────────────────────────────────────────────────────────────────────
// Only the rows near the viewport are rendered (window virtualizer), at a fixed height and with
// fixed column widths, so hovering or scrolling never relays out or repaints the whole list.

const ROW_H = 64;

interface Column {
  key: string;
  label: string;
  sort: SortKey;
  width: number;
  align?: "right";
  hint?: string;
  hideFor?: Scope[];
  render: (f: Film) => ReactNode;
}

const COLUMNS: Column[] = [
  {
    key: "title", label: "Film", sort: "title", width: 300,
    render: (f) => (
      <div className="flex items-center gap-3">
        <Poster film={f} className="w-9 shrink-0 rounded-md" sizes="36px" compact />
        <div className="min-w-0">
          <p className="truncate font-medium text-fog-100">
            {f.title}
            {f.tmdb_type === "tv" && <SeriesTag className="ml-2 align-middle" />}
          </p>
          <p className="truncate text-xs text-fog-500">
            {f.directors.slice(0, 2).join(", ")}
            {f.directors.length > 2 && ` +${f.directors.length - 2}`}
          </p>
        </div>
      </div>
    ),
  },
  { key: "year", label: "Year", sort: "year", width: 64, align: "right", render: (f) => <span className="num text-fog-400">{f.year ?? "—"}</span> },
  { key: "rating", label: "You", sort: "rating", width: 104, hideFor: ["watchlist"], render: (f) => <Stars value={f.rating} size={11} className="text-gold-400" /> },
  {
    key: "fit", label: "Fit", sort: "fit", width: 128, hideFor: ["rated", "liked", "favorites"],
    render: (f) => (f.fit ? <FitBadge fit={f.fit} className="text-[13px]" /> : <span className="text-fog-600">—</span>),
  },
  { key: "avg", label: "Crowd", sort: "avg_rating", width: 72, align: "right", render: (f) => <span className="num text-fog-200">{fmtRating(f.avg_rating)}</span> },
  { key: "diff", label: "Δ", sort: "diff", width: 64, align: "right", hideFor: ["watchlist"], render: (f) => <DiffBadge diff={f.diff} className="text-[13px]" /> },
  {
    key: "popgap", label: "Pop Δ", sort: "pop_gap", width: 88, align: "right", hideFor: ["watchlist"],
    hint: "Your rating vs popularity: + you rate it higher than its popularity suggests (underrated), − lower (overrated)",
    render: (f) => f.pop_gap == null ? <span className="text-fog-600">—</span> : (
      <span className={clsx("num text-[13px] font-medium", gapTone(f.pop_gap))} title={f.pop_gap > 0 ? "Underrated: you rate it above its popularity" : "Overrated: you rate it below its popularity"}>
        {f.pop_gap > 0 ? "+" : f.pop_gap < 0 ? "−" : ""}{Math.abs(f.pop_gap)}
      </span>
    ),
  },
  { key: "count", label: "Ratings", sort: "rating_count", width: 80, align: "right", render: (f) => <span className="num text-fog-400">{compact(f.rating_count)}</span> },
  { key: "pop", label: "Popularity", sort: "popularity", width: 96, align: "right", render: (f) => <span className="num text-fog-300" title="Ratings + 5 × reviews">{compact(f.popularity_score)}</span> },
  { key: "runtime", label: "Runtime", sort: "runtime", width: 84, align: "right", render: (f) => <span className="num text-fog-400">{runtime(f.runtime_min) ?? "—"}</span> },
  { key: "genres", label: "Genres", sort: "genre", width: 190, render: (f) => <span className="block truncate text-fog-400">{[...f.genres].sort().join(", ")}</span> },
  { key: "cast", label: "Starring", sort: "lead", width: 210, render: (f) => <span className="block truncate text-fog-500">{f.cast.slice(0, 3).join(", ")}</span> },
];

export function FilmTable({
  films, scope, onOpen, sort, order, onSort,
}: ViewProps & { sort: SortKey; order: "asc" | "desc"; onSort: (s: SortKey) => void }) {
  const cols = COLUMNS.filter((c) => !c.hideFor?.includes(scope));
  const bodyRef = useRef<HTMLTableSectionElement>(null);
  const [margin, setMargin] = useState(0);
  useLayoutEffect(() => {
    // Distance from the top of the page to the first row; changes when the filter bar wraps.
    const m = Math.round((bodyRef.current?.getBoundingClientRect().top ?? 0) + window.scrollY);
    if (Math.abs(m - margin) > 1) setMargin(m);
  });
  const v = useWindowVirtualizer({ count: films.length, estimateSize: () => ROW_H, overscan: 10, scrollMargin: margin });
  const rows = v.getVirtualItems();
  const padTop = rows.length ? rows[0].start - margin : 0;
  const padBottom = rows.length ? v.getTotalSize() - (rows[rows.length - 1].end - margin) : 0;

  return (
    <div className="surface overflow-x-auto">
      <table className="w-full table-fixed border-collapse text-[13px]" style={{ minWidth: cols.reduce((n, c) => n + c.width, 0) }}>
        <colgroup>
          {cols.map((c) => <col key={c.key} style={{ width: c.width }} />)}
        </colgroup>
        <thead>
          <tr className="border-b border-white/[0.06]">
            {cols.map((c) => {
              const active = sort === c.sort;
              return (
                <th key={c.key} className={clsx("px-3 py-2 font-normal first:pl-4", c.align === "right" ? "text-right" : "text-left")} aria-sort={active ? (order === "asc" ? "ascending" : "descending") : undefined}>
                  <button
                    onClick={() => onSort(c.sort)}
                    title={c.hint ?? `Sort by ${c.label === "Δ" ? "you vs crowd" : c.label.toLowerCase()}`}
                    className={clsx(
                      "eyebrow group/h -mx-1.5 inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-1 hover:bg-white/[0.04] hover:text-fog-100",
                      c.align === "right" && "flex-row-reverse",
                      active && "text-gold-300",
                    )}
                  >
                    {c.label}
                    {active ? (
                      order === "asc" ? <ArrowUp size={11} /> : <ArrowDown size={11} />
                    ) : (
                      <ArrowUpDown size={11} className="opacity-0 group-hover/h:opacity-60" />
                    )}
                  </button>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody ref={bodyRef}>
          {padTop > 0 && <tr aria-hidden style={{ height: padTop }} />}
          {rows.map((r) => {
            const f = films[r.index];
            return (
              <tr
                key={f.film_id}
                onClick={() => onOpen(f.id)}
                style={{ height: ROW_H }}
                className="cursor-pointer border-b border-white/[0.035] hover:bg-white/[0.03]"
              >
                {cols.map((c) => (
                  <td key={c.key} className={clsx("overflow-hidden px-3 align-middle first:pl-4", c.align === "right" && "text-right")}>
                    {c.render(f)}
                  </td>
                ))}
              </tr>
            );
          })}
          {padBottom > 0 && <tr aria-hidden style={{ height: padBottom }} />}
        </tbody>
      </table>
    </div>
  );
}
