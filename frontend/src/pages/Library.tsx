import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { motion } from "motion/react";
import clsx from "clsx";
import { api, type Scope } from "../lib/api";
import { SCOPES, SORTS, activeFilterCount, toApiParams, useLibraryState } from "../lib/filters";
import { FilterBar, ViewControls } from "../components/FilterBar";
import { FilmTable, PosterGrid } from "../components/FilmViews";
import { FilmDrawer } from "../components/FilmDrawer";
import { Spinner } from "../components/ui";

const HEADINGS: Record<Scope, { title: string; blurb: string }> = {
  rated: { title: "Your ratings", blurb: "Every film you've scored, against the crowd." },
  watched: { title: "Everything watched", blurb: "Rated or not, every film you've logged." },
  watchlist: { title: "The watchlist", blurb: "What's waiting. Filter by runtime for a quick one tonight." },
  liked: { title: "Films you loved", blurb: "Every heart you've given." },
  favorites: { title: "Favourites", blurb: "The four on your profile." },
  all: { title: "The whole archive", blurb: "Rated, watched, wanted and liked." },
};

export function LibraryPage() {
  const { state, setScope } = useLibraryState();
  const h = HEADINGS[state.scope];
  return (
    <div className="px-5 pb-24 pt-10 md:px-10 lg:px-12">
      <header className="flex flex-wrap items-end justify-between gap-6">
        <div>
          <p className="eyebrow">Library</p>
          <h1 className="display mt-3 text-5xl leading-none text-fog-50 md:text-6xl">{h.title}</h1>
          <p className="mt-3 text-[14px] text-fog-400">{h.blurb}</p>
        </div>
        <nav className="flex gap-1 rounded-full border border-white/[0.06] bg-white/[0.02] p-1">
          {SCOPES.map((s) => (
            <button
              key={s.value}
              onClick={() => setScope(s.value)}
              className={clsx(
                "relative rounded-full px-3.5 py-1.5 text-[13px] transition-colors",
                state.scope === s.value ? "text-ink-950" : "text-fog-400 hover:text-fog-100",
              )}
            >
              {state.scope === s.value && (
                <motion.span layoutId="scope-pill" className="absolute inset-0 rounded-full bg-fog-100" transition={{ type: "spring", bounce: 0.18, duration: 0.5 }} />
              )}
              <span className="relative">{s.label}</span>
            </button>
          ))}
        </nav>
      </header>
      <LibraryBrowser />
    </div>
  );
}

/** Sticky filters + results (grid/table) + film drawer. Used by Library and Watchlist pages. */
export function LibraryBrowser({ fixedScope }: { fixedScope?: Scope }) {
  const { state, update } = useLibraryState(fixedScope);
  const params = toApiParams(state);
  const { data, isFetching, isLoading, error } = useQuery({
    queryKey: ["films", params],
    queryFn: () => api.films(params),
    placeholderData: keepPreviousData,
  });
  const filtered = activeFilterCount(state) > 0;

  const open = (id: string) => update({ film: id });
  const onSort = (s: (typeof SORTS)[number]["value"]) =>
    update(
      s === state.sort
        ? { order: state.order === "asc" ? "desc" : "asc" }
        : { sort: s, order: SORTS.find((x) => x.value === s)!.defaultOrder },
    );

  return (
    <>
      <div className="sticky top-[57px] z-20 -mx-5 mt-8 border-b border-white/[0.05] bg-ink-950/75 px-5 py-3 backdrop-blur-xl md:-mx-10 md:px-10 lg:top-0 lg:-mx-12 lg:px-12">
        <FilterBar state={state} />
      </div>

      <div className="mb-6 mt-5 flex items-center gap-2 text-[13px] text-fog-500">
        {data && (
          <span>
            <span className="num text-fog-200">{data.total.toLocaleString()}</span> {data.total === 1 ? "film" : "films"}
            {filtered && " match"}
          </span>
        )}
        {isFetching && <Spinner className="text-fog-500" />}
        <div className="ml-auto">
          <ViewControls state={state} />
        </div>
      </div>

      {error ? (
        <Empty title="Couldn't reach the server" body={`Is \`python run.py\` running? (${String((error as Error).message)})`} />
      ) : isLoading ? (
        <SkeletonGrid />
      ) : data && data.items.length === 0 ? (
        <Empty
          title={filtered ? "Nothing matches" : "Nothing here yet"}
          body={filtered ? "Loosen a filter or two." : "Sync your Letterboxd export from the sidebar to fill the library."}
        />
      ) : data ? (
        <div className={clsx("transition-opacity duration-200", isFetching && "opacity-60")}>
          {state.view === "grid" ? (
            <PosterGrid films={data.items} scope={state.scope} onOpen={open} />
          ) : (
            <FilmTable films={data.items} scope={state.scope} onOpen={open} sort={state.sort} order={state.order} onSort={onSort} />
          )}
        </div>
      ) : null}

      <FilmDrawer id={state.film} onClose={() => update({ film: null })} onPick={(patch) => update({ ...patch, film: null })} />
    </>
  );
}

function Empty({ title, body }: { title: string; body: string }) {
  return (
    <div className="grid place-items-center rounded-3xl border border-dashed border-white/[0.08] px-6 py-24 text-center">
      <p className="display text-4xl text-fog-100">{title}</p>
      <p className="mt-3 max-w-sm text-sm text-fog-500">{body}</p>
    </div>
  );
}

function SkeletonGrid() {
  return (
    <div className="grid grid-cols-[repeat(auto-fill,minmax(132px,1fr))] gap-x-5 gap-y-8">
      {Array.from({ length: 18 }, (_, i) => (
        <div key={i} className="animate-pulse">
          <div className="aspect-[2/3] rounded-xl bg-ink-800" />
          <div className="mt-3 h-3 w-3/4 rounded bg-ink-800" />
          <div className="mt-2 h-2.5 w-1/2 rounded bg-ink-850" />
        </div>
      ))}
    </div>
  );
}
