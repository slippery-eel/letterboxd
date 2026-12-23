import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bookmark, ExternalLink, KeyRound, RefreshCw, Sparkles } from "lucide-react";
import clsx from "clsx";
import { api, type AiKind, type AiStatus, type WatchLaterPick } from "../lib/api";
import { relative } from "../lib/format";
import { Markdown } from "../components/Markdown";
import { Segmented } from "../components/Segmented";
import { Spinner } from "../components/ui";

const TABS: { value: AiKind; label: string; blurb: string; wait: number }[] = [
  { value: "taste", label: "Taste profile", blurb: "A warm read of what you love and why, written from your ratings.", wait: 10 },
  { value: "roast", label: "Roast", blurb: "The same data, in the hands of your most insufferable film-snob friend.", wait: 10 },
  { value: "watch_later", label: "Watch later", blurb: "Twelve films you haven't seen, chosen from abstract taste signals rather than your watched list.", wait: 35 },
];

export function InsightsPage() {
  const [sp, setSp] = useSearchParams();
  const tab = TABS.find((t) => t.value === sp.get("tab")) ?? TABS[0];
  const { data: s } = useQuery({ queryKey: ["ai"], queryFn: api.ai });
  // Only ever held in memory for this tab; gone on reload. Never written to storage or the server.
  const [key, setKey] = useState("");

  return (
    <div className="mx-auto max-w-[980px] px-6 pt-16 pb-24 lg:px-12">
      <p className="eyebrow">Insights</p>
      <h1 className="display mt-4 text-6xl leading-[0.95] text-fog-50 md:text-7xl">Taste, roasted and recommended</h1>
      <p className="mt-5 max-w-xl text-[14px] leading-relaxed text-fog-500">
        Written by {s?.model ?? "GPT-4o-mini"} from your ratings. When you generate, a summary of your ratings
        (top and bottom films, directors, genres) is sent to OpenAI; nothing else leaves this computer.
      </p>

      {s && <KeyPanel s={s} value={key} onChange={setKey} />}

      <div className="mt-10">
        <Segmented id="insights" options={TABS.map((t) => ({ value: t.value, label: t.label }))} value={tab.value}
          onChange={(v) => setSp(v && v !== "taste" ? { tab: v } : {}, { replace: true })} />
      </div>

      {s ? <Panel key={tab.value} tab={tab} s={s} apiKey={key} /> : <div className="mt-16 grid place-items-center text-fog-500"><Spinner /></div>}
    </div>
  );
}

function KeyPanel({ s, value, onChange }: { s: AiStatus; value: string; onChange: (v: string) => void }) {
  if (s.env_key)
    return (
      <p className="mt-6 inline-flex items-center gap-2 text-[12.5px] text-fog-500">
        <KeyRound size={14} className="text-gold-400" /> Using the OpenAI key from <code className="text-fog-300">OPENAI_API_KEY</code>.
      </p>
    );
  return (
    <label className="surface mt-8 flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <KeyRound size={16} className="shrink-0 text-gold-400" />
      <span className="text-[13px] text-fog-300">OpenAI API key</span>
      <input
        type="password"
        autoComplete="off"
        spellCheck={false}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="sk-…"
        className="min-w-[220px] flex-1 rounded-lg border border-white/[0.07] bg-ink-950/60 px-3 py-1.5 font-mono text-[13px] text-fog-100 outline-none placeholder:text-fog-600 focus:border-gold-400/50"
      />
      <span className="basis-full text-[11.5px] text-fog-600">
        Kept in this tab's memory only: it's sent with each request and never saved. Or set OPENAI_API_KEY before starting the app.
      </span>
    </label>
  );
}

function Panel({ tab, s, apiKey }: { tab: (typeof TABS)[number]; s: AiStatus; apiKey: string }) {
  const qc = useQueryClient();
  const result = s.results[tab.value];
  const gen = useMutation({
    mutationFn: () => api.generateAi(tab.value, apiKey.trim() || undefined),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["ai"] }),
  });
  const canRun = (s.env_key || apiKey.trim().length > 0) && s.rated >= s.min_rated;
  const why = s.rated < s.min_rated ? `Rate at least ${s.min_rated} films first.` : !canRun ? "Add an API key above." : null;

  return (
    <section className="mt-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="max-w-lg text-[14px] text-fog-400">{tab.blurb}</p>
          {result && (
            <p className="mt-1.5 text-[12px] text-fog-600">
              Generated {relative(result.created_at)} · {result.model}
              {result.stale && <span className="text-gold-400/80"> · your ratings have changed since</span>}
            </p>
          )}
        </div>
        <button className={result ? "btn-ghost" : "btn-primary"} disabled={!canRun || gen.isPending} title={why ?? undefined} onClick={() => gen.mutate()}>
          {result ? <RefreshCw size={15} className={gen.isPending ? "animate-spin" : undefined} /> : <Sparkles size={15} />}
          {gen.isPending ? "Writing…" : result ? "Regenerate" : "Generate"}
        </button>
      </div>

      {gen.isError && (
        <p className="mt-5 rounded-xl border border-danger-400/30 bg-danger-400/[0.06] px-4 py-3 text-[13px] text-danger-400">{(gen.error as Error).message}</p>
      )}

      <div className={clsx("mt-6 transition-opacity", gen.isPending && result && "opacity-40")}>
        {gen.isPending && !result ? (
          <Waiting seconds={tab.wait} />
        ) : !result ? (
          <div className="surface grid place-items-center px-6 py-16 text-center">
            <Sparkles className="text-gold-400/70" />
            <p className="mt-4 text-[14px] text-fog-400">Nothing written yet.</p>
            {why && <p className="mt-1 text-[12.5px] text-fog-600">{why}</p>}
          </div>
        ) : tab.value === "watch_later" ? (
          <Picks content={result.content as { picks: WatchLaterPick[]; signals: string }} />
        ) : (
          <article className="surface px-6 py-7 md:px-10 md:py-9">
            <Markdown text={result.content as string} accent={tab.value === "roast" ? "danger" : "gold"} />
          </article>
        )}
      </div>
      {gen.isPending && result && <Waiting seconds={tab.wait} compact />}
    </section>
  );
}

function Waiting({ seconds, compact }: { seconds: number; compact?: boolean }) {
  const [t, setT] = useState(0);
  useEffect(() => {
    const id = setInterval(() => setT((x) => x + 1), 1000);
    return () => clearInterval(id);
  }, []);
  return (
    <div className={clsx("flex items-center justify-center gap-3 text-[13px] text-fog-500", compact ? "mt-4" : "surface py-16")}>
      <Spinner /> {t}s · usually about {seconds}s
    </div>
  );
}

function Picks({ content }: { content: { picks: WatchLaterPick[]; signals: string } }) {
  return (
    <>
      <ol className="grid gap-4 md:grid-cols-2">
        {content.picks.map((p, i) => (
          <li key={p.title + i} className="surface flex flex-col p-5" style={{ animation: `rise 0.5s ${i * 40}ms var(--ease-out-expo) both` }}>
            <div className="flex items-baseline gap-3">
              <span className="num text-[11px] font-semibold tracking-[0.18em] text-fog-600">{String(i + 1).padStart(2, "0")}</span>
              <h3 className="display min-w-0 text-[26px] leading-[1.05] text-fog-50">{p.title}</h3>
            </div>
            <p className="num mt-1 pl-8 text-[12px] text-fog-500">{[p.year, p.director].filter(Boolean).join(" · ")}</p>
            <p className="mt-3 text-[13.5px] leading-relaxed text-fog-300">{p.description}</p>
            <p className="mt-2 text-[13px] leading-relaxed text-fog-400">
              <span className="text-gold-300">Why it fits · </span>
              {p.why_it_fits}
            </p>
            <div className="mt-auto pt-4">
              {p.on_watchlist && p.id ? (
                <Link to={`/watchlist?film=${p.id}`} className="chip" data-active="true">
                  <Bookmark size={13} /> Already on your watchlist
                </Link>
              ) : (
                <a
                  className="chip"
                  href={`https://letterboxd.com/search/films/${encodeURIComponent([p.title, p.year].filter(Boolean).join(" "))}/`}
                  target="_blank"
                  rel="noreferrer"
                >
                  Find on Letterboxd <ExternalLink size={12} />
                </a>
              )}
            </div>
          </li>
        ))}
      </ol>
      <details className="surface mt-6 px-6 py-4 text-[13px] text-fog-400">
        <summary className="cursor-pointer text-fog-300">The taste signals these were picked from</summary>
        <p className="mt-2 text-[12px] text-fog-600">
          Distilled first, without any titles or names, so the recommender isn't steered toward films you've already seen.
        </p>
        <div className="mt-4">
          <Markdown text={content.signals} />
        </div>
      </details>
    </>
  );
}
