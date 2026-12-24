// Library state lives in the URL (?scope=watchlist&genre=Drama&runtime=short…) so views are
// bookmarkable and the back button works.

import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router";
import type { Kind, Popularity, Scope, SortKey } from "./api";

export const SCOPES: { value: Scope; label: string }[] = [
  { value: "rated", label: "Rated" },
  { value: "watched", label: "Watched" },
  { value: "watchlist", label: "Watchlist" },
  { value: "liked", label: "Liked" },
  { value: "all", label: "Everything" },
];

export const RUNTIMES = {
  short: { label: "Under 1 hr", max: 59 },
  "60-90": { label: "1 – 1½ hr", min: 60, max: 90 },
  "90-120": { label: "1½ – 2 hr", min: 91, max: 120 },
  "120-150": { label: "2 – 2½ hr", min: 121, max: 150 },
  long: { label: "Over 2½ hr", min: 151 },
} as const satisfies Record<string, { label: string; min?: number; max?: number }>;
export type RuntimeKey = keyof typeof RUNTIMES;

export const POPULARITY_LABELS: Record<Popularity, string> = {
  niche: "Niche · <10K",
  emerging: "Emerging · 10K–100K",
  mainstream: "Mainstream · 100K–500K",
  hit: "Hit · 500K–1M",
  blockbuster: "Blockbuster · 1M+",
};

export const SORTS: { value: SortKey; label: string; scopes?: Scope[]; defaultOrder: "asc" | "desc" }[] = [
  { value: "fit", label: "Best fit for you", defaultOrder: "desc", scopes: ["watchlist", "all"] },
  { value: "rating", label: "Your rating", defaultOrder: "desc" },
  { value: "avg_rating", label: "Community rating", defaultOrder: "desc" },
  { value: "diff", label: "You vs crowd", defaultOrder: "desc" },
  { value: "pop_gap", label: "You vs popularity", defaultOrder: "desc" },
  { value: "popularity", label: "Popularity", defaultOrder: "desc" },
  { value: "rating_count", label: "Number of ratings", defaultOrder: "desc" },
  { value: "runtime", label: "Runtime", defaultOrder: "asc" },
  { value: "year", label: "Release year", defaultOrder: "desc" },
  { value: "title", label: "Title", defaultOrder: "asc" },
  { value: "genre", label: "Genre", defaultOrder: "asc" },
  { value: "lead", label: "Lead actor", defaultOrder: "asc" },
  { value: "rated_at", label: "Date rated", defaultOrder: "desc", scopes: ["rated"] },
  { value: "added", label: "Date added", defaultOrder: "desc", scopes: ["watchlist"] },
];

const DEFAULT_SORT: Record<Scope, SortKey> = {
  rated: "rating",
  watched: "avg_rating",
  watchlist: "fit",
  liked: "rating",
  favorites: "rating",
  all: "title",
};

export const MULTI_KEYS = ["genre", "director", "actor", "country", "decade", "popularity"] as const;
export type MultiKey = (typeof MULTI_KEYS)[number];

export interface LibraryState {
  scope: Scope;
  q: string;
  genre: string[];
  director: string[];
  actor: string[];
  country: string[];
  decade: string[];
  popularity: string[];
  runtime: RuntimeKey | null;
  kind: Kind | null;
  sort: SortKey;
  order: "asc" | "desc";
  view: "grid" | "table";
  film: string | null;
}

/** URL-held library state. `fixedScope` pins the scope (the Watchlist page). */
export function useLibraryState(fixedScope?: Scope) {
  const [sp, setSp] = useSearchParams();

  const state: LibraryState = useMemo(() => {
    const scope = fixedScope ?? ((SCOPES.some((s) => s.value === sp.get("scope")) ? sp.get("scope") : "rated") as Scope);
    const sort = (sp.get("sort") as SortKey) || DEFAULT_SORT[scope];
    const runtime = sp.get("runtime");
    return {
      scope,
      q: sp.get("q") ?? "",
      genre: sp.getAll("genre"),
      director: sp.getAll("director"),
      actor: sp.getAll("actor"),
      country: sp.getAll("country"),
      decade: sp.getAll("decade"),
      popularity: sp.getAll("popularity"),
      runtime: runtime && runtime in RUNTIMES ? (runtime as RuntimeKey) : null,
      kind: sp.get("kind") === "film" || sp.get("kind") === "series" ? (sp.get("kind") as Kind) : null,
      sort,
      order: (sp.get("order") as "asc" | "desc") || (SORTS.find((s) => s.value === sort)?.defaultOrder ?? "desc"),
      view: sp.get("view") === "table" ? "table" : "grid",
      film: sp.get("film"),
    };
  }, [sp, fixedScope]);

  const update = useCallback(
    (patch: Partial<Record<keyof LibraryState, string | string[] | null>>, opts: { replace?: boolean } = {}) => {
      setSp(
        (prev) => {
          const next = new URLSearchParams(prev);
          for (const [k, v] of Object.entries(patch)) {
            next.delete(k);
            if (Array.isArray(v)) v.forEach((x) => next.append(k, x));
            else if (v !== null && v !== undefined && v !== "") next.set(k, v);
          }
          return next;
        },
        { replace: opts.replace },
      );
    },
    [setSp],
  );

  const setScope = useCallback(
    // Changing scope resets sort to that scope's default (e.g. watchlist has no "your rating").
    (scope: Scope) => update({ scope, sort: null, order: null }),
    [update],
  );

  const clearFilters = useCallback(
    () => update({ q: null, genre: null, director: null, actor: null, country: null, decade: null, popularity: null, runtime: null, kind: null }),
    [update],
  );

  return { state, update, setScope, clearFilters };
}

/** Turn URL state into /api/films query params. */
export function toApiParams(s: LibraryState): Record<string, unknown> {
  const rt = s.runtime ? (RUNTIMES[s.runtime] as { min?: number; max?: number }) : null;
  return {
    scope: s.scope,
    q: s.q || undefined,
    genre: s.genre,
    director: s.director,
    actor: s.actor,
    country: s.country,
    decade: s.decade,
    popularity: s.popularity,
    runtime_min: rt?.min,
    runtime_max: rt?.max,
    kind: s.kind ?? undefined,
    sort: s.sort,
    order: s.order,
    cast_limit: 4,
  };
}

export function activeFilterCount(s: LibraryState): number {
  return MULTI_KEYS.reduce((n, k) => n + s[k].length, 0) + (s.runtime ? 1 : 0) + (s.kind ? 1 : 0) + (s.q ? 1 : 0);
}
