import { useMemo, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "motion/react";
import { Shuffle } from "lucide-react";
import clsx from "clsx";
import { api, type Film, type Kind } from "../lib/api";
import { type RuntimeKey, toApiParams, useLibraryState } from "../lib/filters";
import { compact, rating as fmtRating, runtime } from "../lib/format";
import { FitReasonLine } from "../components/ui";
import { LibraryBrowser } from "./Library";

const TIMES: { value: RuntimeKey | null; label: string }[] = [
  { value: null, label: "Any length" },
  { value: "short", label: "Under 1 hr" },
  { value: "60-90", label: "≈ 90 min" },
  { value: "90-120", label: "≈ 2 hr" },
  { value: "120-150", label: "≈ 2½ hr" },
  { value: "long", label: "Epic" },
];
const KINDS: { value: Kind | null; label: string }[] = [
  { value: null, label: "Both" },
  { value: "film", label: "Films" },
  { value: "series", label: "Series" },
];

export function WatchlistPage() {
  const { state, update } = useLibraryState("watchlist");
  const { data: overview } = useQuery({ queryKey: ["overview"], queryFn: api.overview });
  const wl = overview?.watchlist;

  return (
    <div className="px-5 pb-24 pt-10 md:px-10 lg:px-12">
      <header>
        <p className="eyebrow">Watchlist</p>
        <h1 className="display mt-3 text-5xl leading-none text-fog-50 md:text-7xl">What's on tonight?</h1>
        {wl && (
          <p className="mt-4 max-w-2xl text-[15px] leading-relaxed text-fog-400">
            <span className="text-fog-100">{wl.count} titles</span> waiting
            {wl.runtime_known > 0 && <> · about <span className="text-fog-100">{wl.hours.toLocaleString()} hours</span>{wl.runtime_known < wl.count && " known"}</>}
            {wl.under_60_min > 0 && <> · {wl.under_60_min} under an hour</>}
            {wl.series > 0 && <> · {wl.series} series</>}
          </p>
        )}

        <div className="mt-8 flex flex-wrap items-center gap-3">
          <Segmented options={TIMES} value={state.runtime} onChange={(v) => update({ runtime: v })} id="time" />
          <Segmented options={KINDS} value={state.kind} onChange={(v) => update({ kind: v })} id="kind" />
        </div>
      </header>

      <Picks onOpen={(id) => update({ film: id })} />

      <h2 className="display mt-16 text-3xl text-fog-100">Everything on the list</h2>
      <LibraryBrowser fixedScope="watchlist" />
    </div>
  );
}

function Segmented<T extends string>({ options, value, onChange, id }: {
  options: { value: T | null; label: string }[];
  value: T | null;
  onChange: (v: T | null) => void;
  id: string;
}) {
  return (
    <div className="flex flex-wrap gap-1 rounded-full border border-white/[0.06] bg-white/[0.02] p-1">
      {options.map((o) => {
        const on = o.value === value;
        return (
          <button
            key={o.label}
            onClick={() => onChange(o.value)}
            className={clsx("relative rounded-full px-3.5 py-1.5 text-[13px] transition-colors", on ? "text-ink-950" : "text-fog-400 hover:text-fog-100")}
          >
            {on && <motion.span layoutId={`seg-${id}`} initial={false} className="absolute inset-0 rounded-full bg-gold-400" transition={{ type: "spring", bounce: 0.18, duration: 0.5 }} />}
            <span className="relative">{o.label}</span>
          </button>
        );
      })}
    </div>
  );
}

/** Three standout picks for the current time/type filters; shuffle draws from the top dozen. */
function Picks({ onOpen }: { onOpen: (id: string) => void }) {
  const { state } = useLibraryState("watchlist");
  const params = { ...toApiParams({ ...state, sort: "fit", order: "desc" }), limit: 12, cast_limit: 0 };
  const { data, isLoading } = useQuery({
    queryKey: ["films", params],
    queryFn: () => api.films(params),
    placeholderData: keepPreviousData,
  });
  const [seed, setSeed] = useState(0);
  const pool = (data?.items ?? []).filter((f) => f.fit);

  const picks = useMemo(() => {
    if (seed === 0) return pool.slice(0, 3);
    // Weighted draw without replacement: higher fit = likelier, so shuffles stay good.
    const rnd = mulberry32(seed);
    const left = [...pool];
    const out: Film[] = [];
    while (out.length < 3 && left.length) {
      const weights = left.map((f) => Math.exp((f.fit!.rating - 4) * 2.5));
      let x = rnd() * weights.reduce((a, b) => a + b, 0);
      const i = weights.findIndex((w) => (x -= w) <= 0);
      out.push(left.splice(i < 0 ? 0 : i, 1)[0]);
    }
    return out;
  }, [pool, seed]);

  if (isLoading) return <div className="mt-10 grid gap-5 md:grid-cols-3">{[0, 1, 2].map((i) => <div key={i} className="aspect-[16/10] animate-pulse rounded-2xl bg-ink-850" />)}</div>;
  if (!picks.length) {
    return (
      <p className="mt-10 rounded-2xl border border-dashed border-white/[0.08] px-6 py-10 text-center text-sm text-fog-500">
        Nothing to suggest for that combination yet. Try another length, or fetch details for more of the list.
      </p>
    );
  }

  return (
    <section className="mt-10">
      <div className="mb-4 flex items-baseline justify-between">
        <h2 className="eyebrow">{seed === 0 ? "Best fits for you" : "A few more ideas"}</h2>
        {pool.length > 3 && (
          <button onClick={() => setSeed(Date.now() % 2 ** 31)} className="chip h-7 text-xs">
            <Shuffle size={12} /> Shuffle
          </button>
        )}
      </div>
      <div className="grid gap-5 md:grid-cols-3">
        <AnimatePresence mode="popLayout" initial={false}>
          {picks.map((f, i) => (
            <motion.button
              key={`${seed}-${f.film_id}`}
              layout
              initial={{ opacity: 0, y: 14 }}
              animate={{ opacity: 1, y: 0, transition: { delay: i * 0.06, duration: 0.5, ease: [0.16, 1, 0.3, 1] } }}
              exit={{ opacity: 0, scale: 0.97, transition: { duration: 0.15 } }}
              onClick={() => onOpen(f.id)}
              className="group relative overflow-hidden rounded-2xl border border-white/[0.06] bg-ink-850 text-left shadow-poster transition-shadow hover:shadow-lift"
            >
              <div className="relative aspect-[16/9] overflow-hidden bg-ink-800">
                {f.backdrop_url || f.poster_url ? (
                  <img
                    src={(f.backdrop_url ?? f.poster_url)!}
                    alt=""
                    referrerPolicy="no-referrer"
                    loading="lazy"
                    className={clsx(
                      "h-full w-full object-cover transition-transform duration-700 ease-[var(--ease-out-expo)] group-hover:scale-[1.04]",
                      f.backdrop_url ? "opacity-75" : "scale-125 opacity-50 blur-md",
                    )}
                  />
                ) : (
                  <div className="h-full w-full" style={{ background: "radial-gradient(90% 90% at 20% 0%, rgba(232,181,98,0.18), transparent 60%), linear-gradient(160deg, var(--color-ink-750), var(--color-ink-900))" }} />
                )}
                <div className="absolute inset-0 bg-gradient-to-t from-ink-850 via-ink-850/30 to-transparent" />
                <span className="num absolute left-4 top-4 text-[11px] font-semibold tracking-[0.18em] text-fog-100/80">0{i + 1}</span>
                {f.tmdb_type === "tv" && (
                  <span className="absolute right-3 top-3 rounded bg-ink-950/70 px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-[0.14em] text-fog-300 ring-1 ring-white/10 backdrop-blur">
                    Series
                  </span>
                )}
              </div>
              <div className="relative -mt-10 px-4">
                <p className="display line-clamp-2 text-[28px] leading-[0.95] text-fog-50">{f.title}</p>
                <p className="num mt-2 truncate text-[12px] text-fog-400">
                  {[f.year, runtime(f.runtime_min), f.directors.slice(0, 2).join(", ")].filter(Boolean).join(" · ")}
                </p>
              </div>
              <div className="mt-4 border-t border-white/[0.05] px-4 py-3.5">
                <div className="flex flex-wrap items-baseline justify-between gap-x-3">
                  <span className="num whitespace-nowrap text-gold-300">
                    <span className="display text-3xl">{f.fit!.rating.toFixed(1)}</span>
                    <span className="ml-1.5 text-[11px] text-gold-400/70">for you</span>
                  </span>
                  <span className="num whitespace-nowrap text-[11px] text-fog-500">
                    crowd {fmtRating(f.avg_rating)} · {compact(f.rating_count)}
                  </span>
                </div>
                <ul className="mt-2.5 space-y-1 text-[12px]">
                  {f.fit!.reasons.slice(0, 2).map((r) => (
                    <li key={r.kind + r.label} className="flex min-w-0">
                      <FitReasonLine r={r} compact />
                    </li>
                  ))}
                  {f.fit!.reasons.length === 0 && <li className="text-fog-500">Highly rated by the crowd</li>}
                </ul>
              </div>
            </motion.button>
          ))}
        </AnimatePresence>
      </div>
    </section>
  );
}

function mulberry32(a: number) {
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

