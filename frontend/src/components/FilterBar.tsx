import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowDownUp, Clock, LayoutGrid, Rows3, Search, Tv, X } from "lucide-react";
import clsx from "clsx";
import { api, type Kind } from "../lib/api";
import {
  POPULARITY_LABELS, RUNTIMES, SORTS, activeFilterCount,
  type LibraryState, type MultiKey, type RuntimeKey, useLibraryState,
} from "../lib/filters";
import { MultiSelect, SingleSelect } from "./MultiSelect";

export function FilterBar({ state }: { state: LibraryState }) {
  const { update, clearFilters } = useLibraryState();
  const { data: opts } = useQuery({
    queryKey: ["filters", state.scope],
    queryFn: () => api.filters(state.scope),
    staleTime: 5 * 60_000,
  });

  // Search: local input, debounced into the URL.
  const [q, setQ] = useState(state.q);
  useEffect(() => setQ(state.q), [state.q]);
  useEffect(() => {
    if (q === state.q) return;
    const t = setTimeout(() => update({ q: q || null }, { replace: true }), 220);
    return () => clearTimeout(t);
  }, [q, state.q, update]);

  const set = (k: MultiKey) => (v: string[]) => update({ [k]: v });
  const n = activeFilterCount(state);

  const chips: { key: string; label: string; clear: () => void }[] = [
    ...(["genre", "director", "actor", "country", "decade", "popularity"] as MultiKey[]).flatMap((k) =>
      state[k].map((v) => ({
        key: `${k}:${v}`,
        label: k === "decade" ? `${v}s` : k === "popularity" ? POPULARITY_LABELS[v as keyof typeof POPULARITY_LABELS].split(" ·")[0] : v,
        clear: () => update({ [k]: state[k].filter((x) => x !== v) }),
      })),
    ),
    ...(state.runtime ? [{ key: "runtime", label: RUNTIMES[state.runtime].label, clear: () => update({ runtime: null }) }] : []),
    ...(state.kind ? [{ key: "kind", label: state.kind === "film" ? "Films only" : "Series only", clear: () => update({ kind: null }) }] : []),
  ];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <label className="relative mr-1 flex h-8 w-full items-center sm:w-64">
          <Search size={14} className="pointer-events-none absolute left-3 text-fog-500" />
          <input
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search titles"
            className="h-full w-full rounded-full border border-white/[0.08] bg-white/[0.03] pl-9 pr-8 text-[13px] text-fog-100 outline-none transition-colors placeholder:text-fog-600 focus:border-gold-400/40 focus:bg-white/[0.05]"
          />
          {q && (
            <button onClick={() => setQ("")} className="absolute right-2 rounded-full p-1 text-fog-500 hover:text-fog-100" aria-label="Clear search">
              <X size={12} />
            </button>
          )}
        </label>

        <MultiSelect label="Genre" options={(opts?.genres ?? []).map(o => ({ value: String(o.value), count: o.count }))} selected={state.genre} onChange={set("genre")} />
        <MultiSelect label="Director" options={(opts?.directors ?? []).map(o => ({ value: String(o.value), count: o.count }))} selected={state.director} onChange={set("director")} />
        <MultiSelect label="Cast" options={(opts?.actors ?? []).map(o => ({ value: String(o.value), count: o.count }))} selected={state.actor} onChange={set("actor")} />
        <MultiSelect label="Country" options={(opts?.countries ?? []).map(o => ({ value: String(o.value), count: o.count }))} selected={state.country} onChange={set("country")} />
        <MultiSelect
          label="Decade"
          searchable={false}
          width={220}
          options={[...(opts?.decades ?? [])].sort((a, b) => Number(b.value) - Number(a.value)).map((o) => ({ value: String(o.value), label: `${o.value}s`, count: o.count }))}
          selected={state.decade}
          onChange={set("decade")}
        />
        <MultiSelect
          label="Popularity"
          searchable={false}
          width={250}
          options={(opts?.popularity ?? []).map((p) => ({ value: p, label: POPULARITY_LABELS[p] }))}
          selected={state.popularity}
          onChange={set("popularity")}
        />
        {(opts?.kinds ?? []).every((k) => k.count > 0) && (opts?.kinds?.length ?? 0) > 0 && (
          <SingleSelect<Kind>
            label={state.kind === "series" ? "Series" : state.kind === "film" ? "Films" : "Type"}
            icon={<Tv size={13} className="opacity-70" />}
            value={state.kind}
            options={(opts?.kinds ?? []).map((k) => ({ value: k.value, label: `${k.value === "film" ? "Films" : "Series"} · ${k.count}` }))}
            onChange={(v) => update({ kind: v })}
          />
        )}
        <SingleSelect<RuntimeKey>
          label={state.runtime ? RUNTIMES[state.runtime].label : "Runtime"}
          icon={<Clock size={13} className="opacity-70" />}
          value={state.runtime}
          options={(Object.keys(RUNTIMES) as RuntimeKey[]).map((k) => ({ value: k, label: RUNTIMES[k].label }))}
          onChange={(v) => update({ runtime: v })}
        />

      </div>

      {chips.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5">
          {chips.map((c) => (
            <button
              key={c.key}
              onClick={c.clear}
              className="group inline-flex items-center gap-1 rounded-full bg-gold-400/10 py-1 pl-2.5 pr-1.5 text-xs text-gold-200 hover:bg-gold-400/15"
            >
              {c.label}
              <X size={11} className="opacity-60 group-hover:opacity-100" />
            </button>
          ))}
          {n > 1 && (
            <button onClick={clearFilters} className="ml-1 text-xs text-fog-500 hover:text-fog-100">
              Clear all
            </button>
          )}
        </div>
      )}
    </div>
  );
}

/** Sort, direction and grid/table toggle; sits on the results row. */
export function ViewControls({ state }: { state: LibraryState }) {
  const { update } = useLibraryState();
  const sortOptions = SORTS.filter((s) => !s.scopes || s.scopes.includes(state.scope)).filter(
    (s) => !(state.scope === "watchlist" && (s.value === "rating" || s.value === "diff")),
  );
  const sortLabel = SORTS.find((s) => s.value === state.sort)?.label ?? state.sort;
  return (
  <div className="flex items-center gap-2">
    <SingleSelect
      label={<span className="text-fog-200">{sortLabel}</span>}
      icon={<ArrowDownUp size={13} className="opacity-70" />}
      value={state.sort}
      active={false}
      options={sortOptions.map((s) => ({ value: s.value, label: s.label }))}
      onChange={(v) => v && update({ sort: v, order: SORTS.find((s) => s.value === v)!.defaultOrder })}
    />
    <button
      className="chip px-2.5"
      onClick={() => update({ order: state.order === "asc" ? "desc" : "asc" })}
      title={state.order === "asc" ? "Ascending" : "Descending"}
    >
      <span className="num text-[12px]">{state.order === "asc" ? "↑" : "↓"}</span>
    </button>
    <div className="flex rounded-full border border-white/[0.08] bg-white/[0.03] p-0.5">
      {(["grid", "table"] as const).map((v) => (
        <button
          key={v}
          onClick={() => update({ view: v === "grid" ? null : v })}
          className={clsx(
            "grid h-7 w-8 place-items-center rounded-full transition-colors",
            state.view === v ? "bg-white/[0.09] text-fog-50" : "text-fog-500 hover:text-fog-200",
          )}
          aria-label={`${v} view`}
        >
          {v === "grid" ? <LayoutGrid size={14} /> : <Rows3 size={14} />}
        </button>
      ))}
    </div>
  </div>
  );
}
