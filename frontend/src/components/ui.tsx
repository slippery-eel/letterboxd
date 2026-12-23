import { useState } from "react";
import clsx from "clsx";
import type { Film, Fit, FitReason } from "../lib/api";
import { diffTone, signed } from "../lib/format";

/** Five stars with fractional fill (ratings are 0.5–5). */
export function Stars({ value, size = 12, className }: { value: number | null; size?: number; className?: string }) {
  if (value == null) return null;
  return (
    <span className={clsx("inline-flex items-center gap-[2px]", className)} aria-label={`${value} out of 5`}>
      {[0, 1, 2, 3, 4].map((i) => {
        const fill = Math.max(0, Math.min(1, value - i));
        return (
          <svg key={i} width={size} height={size} viewBox="0 0 24 24" aria-hidden>
            <defs>
              <linearGradient id={`s${i}-${fill}`}>
                <stop offset={`${fill * 100}%`} stopColor="currentColor" />
                <stop offset={`${fill * 100}%`} stopColor="currentColor" stopOpacity="0.16" />
              </linearGradient>
            </defs>
            <path
              fill={`url(#s${i}-${fill})`}
              d="M12 2.8l2.75 5.72 6.25.83-4.56 4.36 1.12 6.21L12 16.9l-5.56 3.02 1.12-6.21L3 9.35l6.25-.83z"
            />
          </svg>
        );
      })}
    </span>
  );
}

export function DiffBadge({ diff, className }: { diff: number | null; className?: string }) {
  if (diff == null) return null;
  return (
    <span className={clsx("num text-xs font-medium", diffTone(diff), className)} title="Your rating minus the community average">
      {signed(diff)}
    </span>
  );
}

/** Poster with graceful fallback: a typographic card while there's no image (or it fails). */
/** Widths Letterboxd's image CDN serves for a poster (2:3), as `-0-W-0-H-crop` in the URL. */
const POSTER_WIDTHS = [70, 150, 230, 460, 1000];
const SIZE_IN_URL = /-0-\d+-0-\d+-crop/;

/** srcset over the CDN's sizes, so a 36px thumbnail fetches a 70px image, not the 600px default
 *  (hundreds of full-size posters in a table made every repaint slow). */
export function posterSrcSet(url: string): string | undefined {
  if (!SIZE_IN_URL.test(url)) return undefined;
  return POSTER_WIDTHS.map((w) => `${url.replace(SIZE_IN_URL, `-0-${w}-0-${Math.round(w * 1.5)}-crop`)} ${w}w`).join(", ");
}

/** Poster image; without one, a card tinted by the title. `compact` drops the text, for thumbnails. */
export function Poster({ film, className, sizes, compact }: {
  film: Pick<Film, "title" | "year" | "poster_url">;
  className?: string;
  sizes: string;
  compact?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  const src = film.poster_url && !failed ? film.poster_url : null;
  return (
    <div className={clsx("relative aspect-[2/3] overflow-hidden bg-ink-800", className)}>
      {src ? (
        <img
          src={src}
          srcSet={posterSrcSet(src)}
          alt=""
          sizes={sizes}
          loading="lazy"
          decoding="async"
          referrerPolicy="no-referrer"
          onError={() => setFailed(true)}
          className="absolute inset-0 h-full w-full object-cover"
        />
      ) : (
        <div
          className="absolute inset-0 flex flex-col justify-end p-3"
          style={{
            background: `radial-gradient(120% 70% at 0% 0%, hsl(${hue(film.title)} 45% 22% / 0.55), transparent 60%), linear-gradient(160deg, var(--color-ink-750), var(--color-ink-900))`,
          }}
        >
          <div className="absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-gold-400/30 to-transparent" />
          {!compact && (
            <>
              <p className="display line-clamp-4 text-lg leading-tight text-fog-300">{film.title}</p>
              {film.year && <p className="num mt-1 text-[11px] text-fog-600">{film.year}</p>}
            </>
          )}
        </div>
      )}
    </div>
  );
}

/** Stable hue per title, kept in warm/cool film-stock ranges. */
function hue(title: string) {
  let h = 0;
  for (const ch of title) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  const palette = [28, 36, 200, 215, 345, 160, 260];
  return palette[h % palette.length];
}

export function Spinner({ className }: { className?: string }) {
  return (
    <svg className={clsx("animate-spin", className)} width="14" height="14" viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.2" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

// ── Fit ───────────────────────────────────────────────────────────────────────

const KIND_LABEL: Record<FitReason["kind"], string> = {
  director: "director",
  genre: "genre",
  actor: "actor",
  country: "country",
  decade: "decade",
};

/** One reason as a sentence fragment: "David Lynch · you rate +0.45 vs crowd · 10 films". */
export function FitReasonLine({ r, compact = false }: { r: FitReason; compact?: boolean }) {
  const up = r.effect > 0;
  return (
    <span className="inline-flex min-w-0 items-baseline gap-1.5">
      <span className={clsx("num shrink-0 text-[11px] font-semibold", up ? "text-gold-300" : "text-frost-300")}>
        {up ? "▲" : "▼"} {Math.abs(r.effect).toFixed(2)}
      </span>
      <span className="truncate text-fog-200">{r.label}</span>
      {!compact && (
        <span className="shrink-0 text-[11px] text-fog-500">
          {KIND_LABEL[r.kind]} · {r.films} films
        </span>
      )}
    </span>
  );
}

/** Predicted rating, e.g. "4.6 for you". */
export function FitBadge({ fit, className }: { fit: Fit | null; className?: string }) {
  if (!fit) return null;
  return (
    <span className={clsx("num inline-flex items-baseline gap-1 text-gold-300", className)} title="Predicted rating for you, from your taste history">
      <span className="text-[10px]">★</span>
      <span className="font-semibold">{fit.rating.toFixed(1)}</span>
      <span className="text-[10px] text-gold-400/70">for you</span>
    </span>
  );
}
