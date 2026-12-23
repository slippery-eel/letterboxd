import type { ReactNode } from "react";
import clsx from "clsx";
import { Heart } from "lucide-react";
import type { Film, Scope, SortKey } from "../lib/api";
import { compact, rating as fmtRating, runtime } from "../lib/format";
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

interface Column {
  key: string;
  label: string;
  sort?: SortKey;
  className?: string;
  hideFor?: Scope[];
  render: (f: Film) => ReactNode;
}

const COLUMNS: Column[] = [
  {
    key: "title", label: "Film", sort: "title", className: "min-w-[240px] max-w-[340px]",
    render: (f) => (
      <div className="flex items-center gap-3">
        <Poster film={f} className="w-9 shrink-0 rounded-md" sizes="40px" />
        <div className="min-w-0">
          <p className="truncate font-medium text-fog-100">
            {f.title}
            {f.tmdb_type === "tv" && <SeriesTag className="ml-2 align-middle" />}
          </p>
          <p className="truncate text-xs text-fog-500">
            <span className="num">{f.year}</span>
            {f.directors.length > 0 && <> · {f.directors.slice(0, 2).join(", ")}{f.directors.length > 2 && ` +${f.directors.length - 2}`}</>}
          </p>
        </div>
      </div>
    ),
  },
  { key: "rating", label: "You", sort: "rating", hideFor: ["watchlist"], render: (f) => <Stars value={f.rating} size={11} className="text-gold-400" /> },
  {
    key: "fit", label: "Fit", sort: "fit", hideFor: ["rated", "liked", "favorites"],
    render: (f) => (f.fit ? <FitBadge fit={f.fit} className="text-[13px]" /> : <span className="text-fog-600">—</span>),
  },
  { key: "avg", label: "Crowd", sort: "avg_rating", className: "text-right", render: (f) => <span className="num text-fog-200">{fmtRating(f.avg_rating)}</span> },
  { key: "diff", label: "Δ", sort: "diff", className: "text-right", hideFor: ["watchlist"], render: (f) => <DiffBadge diff={f.diff} className="text-[13px]" /> },
  { key: "count", label: "Ratings", sort: "rating_count", className: "text-right", render: (f) => <span className="num text-fog-400">{compact(f.rating_count)}</span> },
  { key: "runtime", label: "Runtime", sort: "runtime", className: "text-right", render: (f) => <span className="num text-fog-400">{runtime(f.runtime_min) ?? "—"}</span> },
  {
    key: "genres", label: "Genres", className: "max-w-[220px]",
    render: (f) => <span className="line-clamp-1 text-fog-400">{f.genres.join(", ")}</span>,
  },
  {
    key: "cast", label: "Starring", className: "max-w-[240px]",
    render: (f) => <span className="line-clamp-1 text-fog-500">{f.cast.slice(0, 3).join(", ")}</span>,
  },
];

export function FilmTable({
  films, scope, onOpen, sort, order, onSort,
}: ViewProps & { sort: SortKey; order: "asc" | "desc"; onSort: (s: SortKey) => void }) {
  const cols = COLUMNS.filter((c) => !c.hideFor?.includes(scope));
  return (
    <div className="surface overflow-x-auto">
      <table className="w-full border-collapse text-[13px]">
        <thead>
          <tr className="border-b border-white/[0.06]">
            {cols.map((c) => (
              <th key={c.key} className={clsx("px-4 py-3 text-left font-normal", c.className)}>
                {c.sort ? (
                  <button
                    onClick={() => onSort(c.sort!)}
                    className={clsx("eyebrow inline-flex items-center gap-1 hover:text-fog-200", sort === c.sort && "text-gold-300")}
                  >
                    {c.label}
                    {sort === c.sort && <span className="num">{order === "asc" ? "↑" : "↓"}</span>}
                  </button>
                ) : (
                  <span className="eyebrow">{c.label}</span>
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {films.map((f) => (
            <tr
              key={f.film_id}
              onClick={() => onOpen(f.id)}
              className="cursor-pointer border-b border-white/[0.035] transition-colors last:border-0 hover:bg-white/[0.025] [content-visibility:auto] [contain-intrinsic-size:auto_68px]"
            >
              {cols.map((c) => (
                <td key={c.key} className={clsx("px-4 py-2.5 align-middle", c.className)}>
                  {c.render(f)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
