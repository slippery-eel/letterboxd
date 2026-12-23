import { useState, type ReactNode } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bookmark, ExternalLink, Heart, RefreshCw, Star, X } from "lucide-react";
import { api, ApiError } from "../lib/api";
import { compact, date, rating as fmtRating, runtime } from "../lib/format";
import { DiffBadge, FitReasonLine, Poster, Spinner, Stars } from "./ui";

type Pick = Partial<Record<"genre" | "director" | "actor" | "country", string[]>>;

export function FilmDrawer({ id, onClose, onPick }: { id: string | null; onClose: () => void; onPick: (p: Pick) => void }) {
  return (
    <Dialog.Root open={!!id} onOpenChange={(o) => !o && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-ink-950/60 backdrop-blur-[2px] data-[state=open]:animate-[fade-in_200ms_ease-out]" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed inset-y-0 right-0 z-50 w-full max-w-[560px] overflow-y-auto border-l border-white/[0.06] bg-ink-900 shadow-2xl shadow-black outline-none data-[state=open]:animate-[sheet-in_380ms_var(--ease-out-expo)]"
        >
          {id && <DrawerBody id={id} onPick={onPick} />}
          <Dialog.Close className="fixed right-4 top-4 z-10 grid size-9 place-items-center rounded-full bg-ink-950/60 text-fog-300 backdrop-blur hover:text-fog-50" aria-label="Close">
            <X size={16} />
          </Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function DrawerBody({ id, onPick }: { id: string; onPick: (p: Pick) => void }) {
  const qc = useQueryClient();
  const { data: f, isLoading, error } = useQuery({ queryKey: ["film", id], queryFn: () => api.film(id) });
  const [allCast, setAllCast] = useState(false);
  const rescrape = useMutation({
    mutationFn: () => api.rescrape(id),
    onSuccess: (fresh) => {
      qc.setQueryData(["film", id], fresh);
      qc.invalidateQueries({ queryKey: ["films"] });
      qc.invalidateQueries({ queryKey: ["stats"] });
    },
  });

  if (isLoading) {
    return (
      <div className="grid h-80 place-items-center text-fog-500">
        <Spinner />
      </div>
    );
  }
  if (error || !f) {
    return <p className="p-8 text-sm text-danger-400">Couldn't load this film. {String((error as Error)?.message ?? "")}</p>;
  }

  const cast = allCast ? f.cast : f.cast.slice(0, 12);
  const meta = [f.year, runtime(f.runtime_min), f.countries.slice(0, 2).join(", ")].filter(Boolean);

  return (
    <article>
      {/* Hero */}
      <div className="relative">
        <div className="relative aspect-[16/9] overflow-hidden bg-ink-800">
          {f.backdrop_url && <img src={f.backdrop_url} alt="" referrerPolicy="no-referrer" className="h-full w-full object-cover opacity-80" />}
          <div className="absolute inset-0 bg-gradient-to-t from-ink-900 via-ink-900/30 to-transparent" />
        </div>
        <div className="relative -mt-28 flex items-end gap-5 px-7">
          <Poster film={f} className="w-32 shrink-0 rounded-xl shadow-poster ring-1 ring-white/10" sizes="140px" />
          <div className="min-w-0 pb-1">
            <Dialog.Title className="display text-[40px] leading-[0.95] text-fog-50">{f.title}</Dialog.Title>
            <p className="num mt-2 text-[13px] text-fog-400">{meta.join(" · ")}</p>
            {f.directors.length > 0 && (
              <p className="mt-1 text-[13px] text-fog-400">
                by{" "}
                {f.directors.map((d, i) => (
                  <span key={d}>
                    {i > 0 && ", "}
                    <button onClick={() => onPick({ director: [d] })} className="text-fog-100 underline decoration-white/20 underline-offset-4 hover:decoration-gold-400">
                      {d}
                    </button>
                  </span>
                ))}
              </p>
            )}
          </div>
        </div>
      </div>

      <div className="space-y-8 px-7 pb-10 pt-7">
        {/* Numbers */}
        <div className="grid grid-cols-3 gap-px overflow-hidden rounded-2xl bg-white/[0.06]">
          <Stat label="You">
            {f.rating != null ? (
              <div className="flex flex-col gap-1.5">
                <span className="display num text-3xl text-gold-300">{f.rating.toFixed(1)}</span>
                <Stars value={f.rating} size={10} className="text-gold-400" />
              </div>
            ) : f.fit ? (
              <div className="flex flex-col gap-1.5" title="Predicted from your ratings of similar films">
                <span className="display num text-3xl text-gold-300/80">~{f.fit.rating.toFixed(1)}</span>
                <span className="text-[11px] text-fog-500">predicted</span>
              </div>
            ) : (
              <span className="text-sm text-fog-500">{f.in_watchlist ? "On your watchlist" : "Not rated"}</span>
            )}
          </Stat>
          <Stat label="Crowd">
            <span className="display num text-3xl text-fog-100">{fmtRating(f.avg_rating)}</span>
            <span className="num mt-1 block text-[11px] text-fog-500">{compact(f.rating_count)} ratings</span>
          </Stat>
          <Stat label="You vs crowd">
            {f.diff != null ? (
              <DiffBadge diff={f.diff} className="display !text-3xl" />
            ) : f.fit ? (
              <DiffBadge diff={f.fit.vs_crowd} className="display !text-3xl opacity-80" />
            ) : (
              <span className="text-sm text-fog-600">—</span>
            )}
          </Stat>
        </div>

        {f.rating == null && f.fit && (
          <Section title="Why it might land">
            {f.fit.reasons.length ? (
              <ul className="space-y-2 text-[13px]">
                {f.fit.reasons.map((r) => (
                  <li key={r.kind + r.label} className="flex">
                    <FitReasonLine r={r} />
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-[13px] text-fog-500">Nothing in your history says much either way, so this is the crowd average adjusted for how you rate overall.</p>
            )}
            <p className="mt-3 text-[11px] leading-relaxed text-fog-600">
              ▲/▼ = how far above or below the crowd you've rated films with this, on average.
            </p>
          </Section>
        )}

        {(f.liked || f.in_watchlist || f.favorite) && (
          <div className="flex flex-wrap gap-2 text-xs">
            {f.favorite && <Flag icon={<Star size={12} className="fill-current" />}>Profile favourite</Flag>}
            {f.liked && <Flag icon={<Heart size={12} className="fill-current" />}>Liked</Flag>}
            {f.in_watchlist && <Flag icon={<Bookmark size={12} className="fill-current" />}>Watchlist · added {date(f.watchlist_added_at)}</Flag>}
          </div>
        )}

        {f.genres.length > 0 && (
          <Section title="Genres">
            <div className="flex flex-wrap gap-1.5">
              {f.genres.map((g) => (
                <button key={g} onClick={() => onPick({ genre: [g] })} className="chip h-7 text-xs">
                  {g}
                </button>
              ))}
            </div>
          </Section>
        )}

        {f.cast.length > 0 && (
          <Section title="Cast" aside={f.cast.length > 12 && <button onClick={() => setAllCast(!allCast)} className="text-xs text-fog-500 hover:text-fog-100">{allCast ? "Fewer" : `All ${f.cast.length}`}</button>}>
            <div className="grid grid-cols-2 gap-x-6 gap-y-1.5">
              {cast.map((a, i) => (
                <button key={a} onClick={() => onPick({ actor: [a] })} className="group flex items-baseline gap-2 truncate text-left text-[13px]">
                  <span className="num w-5 shrink-0 text-[10px] text-fog-600">{i + 1}</span>
                  <span className="truncate text-fog-300 group-hover:text-gold-200">{a}</span>
                </button>
              ))}
            </div>
          </Section>
        )}

        {f.reviews.length > 0 && (
          <Section title="Your review">
            {f.reviews.map((r, i) => (
              <figure key={i} className="border-l-2 border-gold-400/40 pl-4">
                <blockquote className={r.review.length > 280 ? "whitespace-pre-line text-[14px] leading-relaxed text-fog-300" : "display text-[19px] italic leading-snug text-fog-200"}>{r.review}</blockquote>
                <figcaption className="mt-2 text-xs text-fog-500">Watched {date(r.watched_date)}</figcaption>
              </figure>
            ))}
          </Section>
        )}

        {f.diary.length > 0 && (
          <Section title="Diary">
            <ul className="space-y-1.5 text-[13px]">
              {f.diary.map((d, i) => (
                <li key={i} className="flex items-center justify-between text-fog-400">
                  <span className="num">
                    {date(d.watched_date)}
                    {d.rewatch ? <span className="ml-2 text-[11px] text-fog-500">rewatch</span> : null}
                  </span>
                  <Stars value={d.rating} size={10} className="text-gold-400" />
                </li>
              ))}
            </ul>
          </Section>
        )}

        {f.lists.length > 0 && (
          <Section title="On your lists">
            <ul className="space-y-1 text-[13px] text-fog-300">
              {f.lists.map((l) => (
                <li key={l.list_id}>
                  {l.name} <span className="num text-fog-600">#{l.position}</span>
                </li>
              ))}
            </ul>
          </Section>
        )}

        {f.studios.length > 0 && (
          <p className="text-xs leading-relaxed text-fog-600">{f.studios.join(" · ")}</p>
        )}

        <footer className="flex flex-wrap items-center gap-2 border-t border-white/[0.06] pt-6">
          {f.letterboxd_url && <ExtLink href={f.letterboxd_url}>Letterboxd</ExtLink>}
          {f.imdb_id && <ExtLink href={`https://www.imdb.com/title/${f.imdb_id}/`}>IMDb</ExtLink>}
          {f.tmdb_id && <ExtLink href={`https://www.themoviedb.org/${f.tmdb_type ?? "movie"}/${f.tmdb_id}`}>TMDB</ExtLink>}
          <button onClick={() => rescrape.mutate()} disabled={rescrape.isPending} className="btn-ghost ml-auto h-8 px-3 text-xs" title="Fetch fresh details from Letterboxd">
            {rescrape.isPending ? <Spinner /> : <RefreshCw size={13} />} Refresh
          </button>
        </footer>
        {(rescrape.error || f.scrape_status === "failed") && (
          <p className="-mt-4 text-xs text-danger-400">
            {rescrape.error instanceof ApiError ? rescrape.error.message : f.scrape_error}
          </p>
        )}
      </div>
    </article>
  );
}

function Stat({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="bg-ink-850 px-4 py-4">
      <p className="eyebrow mb-2">{label}</p>
      {children}
    </div>
  );
}

function Section({ title, aside, children }: { title: string; aside?: ReactNode; children: ReactNode }) {
  return (
    <section>
      <div className="mb-3 flex items-baseline justify-between">
        <h3 className="eyebrow">{title}</h3>
        {aside}
      </div>
      {children}
    </section>
  );
}

function Flag({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-gold-400/10 px-2.5 py-1 text-gold-200">
      {icon}
      {children}
    </span>
  );
}

function ExtLink({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a href={href} target="_blank" rel="noreferrer noopener" className="chip h-8 text-xs">
      {children} <ExternalLink size={11} className="opacity-60" />
    </a>
  );
}
