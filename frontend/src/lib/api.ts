// Typed client for the FastAPI backend (api/app.py). All paths are relative: in dev Vite proxies
// /api to :8000, in production FastAPI serves this bundle itself.

export type Scope = "rated" | "watched" | "watchlist" | "liked" | "favorites" | "all";
export type Popularity = "niche" | "emerging" | "mainstream" | "hit" | "blockbuster";
export type SortKey =
  | "title" | "year" | "rating" | "avg_rating" | "diff" | "rating_count" | "popularity" | "pop_gap"
  | "runtime" | "added" | "rated_at" | "watched_at" | "fit" | "genre" | "lead";
export type Kind = "film" | "series";

export interface FitReason {
  kind: "director" | "genre" | "actor" | "country" | "decade";
  label: string;
  effect: number;   // your average rating vs the crowd on films with this, after shrinkage
  films: number;
}

export interface Fit {
  rating: number;     // predicted rating for you
  vs_crowd: number;
  reasons: FitReason[];
}

export interface Film {
  id: string;
  film_id: string;
  title: string;
  year: number | null;
  slug: string | null;
  letterboxd_url: string | null;
  tmdb_id: number | null;
  tmdb_type: string | null;
  imdb_id: string | null;
  runtime_min: number | null;
  release_date: string | null;
  poster_url: string | null;
  backdrop_url: string | null;
  languages: string[];
  avg_rating: number | null;
  rating_count: number | null;
  popularity_score: number | null;
  /** Your-rating percentile minus popularity percentile, -100..100 (+ = underrated by the crowd). */
  pop_gap: number | null;
  review_count: number | null;
  popularity: Popularity | null;
  scrape_status: "ok" | "failed" | "pending";
  scrape_error: string | null;
  scraped_at: string | null;
  rating: number | null;
  rated_at: string | null;
  watched: boolean | null;
  watched_at: string | null;
  in_watchlist: boolean | null;
  watchlist_added_at: string | null;
  liked: boolean | null;
  favorite: boolean | null;
  diff: number | null;
  fit: Fit | null;
  genres: string[];
  directors: string[];
  cast: string[];
  countries: string[];
  studios: string[];
}

export interface FilmDetail extends Film {
  diary: { watched_date: string | null; logged_at: string | null; rating: number | null; rewatch: number; tags: string | null }[];
  reviews: { watched_date: string | null; logged_at: string | null; rating: number | null; review: string }[];
  lists: { list_id: string; name: string; position: number }[];
}

export interface FilmPage {
  total: number;
  items: Film[];
}

export interface Option {
  value: string | number;
  count: number;
}

export interface FilterOptions {
  genres: Option[];
  directors: Option[];
  actors: Option[];
  countries: Option[];
  decades: Option[];
  languages: Option[];
  popularity: Popularity[];
  kinds: { value: Kind; count: number }[];
  runtime: { min: number | null; max: number | null };
  year: { min: number | null; max: number | null };
}

export interface Stats {
  films: number;
  rated: number;
  watched: number;
  watchlist: number;
  liked: number;
  scraped_ok: number;
  scrape_failed: number;
  needs_scrape: number;
  with_runtime: number;
  last_sync: string | null;
  last_import: { source: string; exported_at: string | null; finished_at: string | null } | null;
}

export interface Overview {
  rated: { count: number; my_avg: number | null; community_avg: number | null; avg_diff: number | null };
  watched: { count: number; hours: number; runtime_known: number };
  watchlist: { count: number; hours: number; runtime_known: number; under_60_min: number; series: number };
  liked: number;
  rating_distribution: { rating: number; mine: number; crowd: number }[];
  decades: SummaryRow<number>[];
  genres: SummaryRow[];
  directors: SummaryRow[];
  scatter: { id: string; title: string; year: number | null; rating: number; avg_rating: number }[];
}

export interface SummaryRow<L = string> {
  label: L;
  film_count: number;
  rated_count: number;
  my_avg: number | null;
  community_avg: number | null;
  diff: number | null;
  avg_runtime: number | null;
}

export type AiKind = "taste" | "roast" | "watch_later";

export interface WatchLaterPick {
  title: string;
  year: number | null;
  director: string | null;
  description: string;
  why_it_fits: string;
  id: string | null;
  on_watchlist: boolean;
}

export interface AiResult<C = unknown> {
  created_at: string;
  model: string;
  content: C;
  stale: boolean;
}

export interface AiStatus {
  env_key: boolean;
  model: string;
  rated: number;
  min_rated: number;
  results: {
    taste: AiResult<string> | null;
    roast: AiResult<string> | null;
    watch_later: AiResult<{ picks: WatchLaterPick[]; signals: string }> | null;
  };
}

export interface JobSnapshot {
  id: string;
  kind: "scrape" | "import";
  status: "running" | "done" | "cancelled" | "failed";
  message: string;
  total: number;
  done: number;
  ok: number;
  failed: number;
  current: string | null;
  elapsed_s: number;
  eta_s: number | null;
  errors: { title: string; error: string }[];
  result: Record<string, unknown> | null;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return res.json() as Promise<T>;
}

function qs(params: Record<string, unknown>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((x) => sp.append(k, String(x)));
    else sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, {
    method: "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

export const api = {
  stats: () => request<Stats>("/api/stats"),
  overview: () => request<Overview>("/api/overview"),
  ai: () => request<AiStatus>("/api/ai"),
  /** The key, if given, goes in a header for this one request; it is never stored. */
  generateAi: (kind: AiKind, key?: string) =>
    request<AiResult>(`/api/ai/${kind}`, { method: "POST", headers: key ? { "X-OpenAI-Key": key } : {} }),
  films: (params: Record<string, unknown>) => request<FilmPage>(`/api/films${qs(params)}`),
  film: (id: string) => request<FilmDetail>(`/api/films/${encodeURIComponent(id)}`),
  filters: (scope: Scope) => request<FilterOptions>(`/api/filters${qs({ scope })}`),
  rescrape: (id: string) => post<FilmDetail>(`/api/films/${encodeURIComponent(id)}/scrape`),
  activeJob: () => request<JobSnapshot | null>("/api/jobs/active"),
  startScrape: (body: { limit?: number; include_stale?: boolean; full_refresh?: boolean } = {}) =>
    post<JobSnapshot>("/api/jobs/scrape", body),
  startImport: (body: { open_export_page?: boolean; force?: boolean } = {}) =>
    post<JobSnapshot>("/api/jobs/import", body),
  uploadExport: (file: File, force = false) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<JobSnapshot>(`/api/import/upload${qs({ force: force || undefined })}`, { method: "POST", body: fd });
  },
  cancelJob: (id: string) => post<JobSnapshot>(`/api/jobs/${id}/cancel`),
  jobEventsUrl: (id: string) => `/api/jobs/${id}/events`,
};
