import { Link } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { ArrowRight } from "lucide-react";
import { api } from "../lib/api";

const COPY = {
  overview: {
    eyebrow: "Overview · phase 5",
    title: "A life in the dark",
    body: "You vs the crowd, rating distributions, genre and decade maps. The charts land in phase 5. Until then, here's the headline.",
  },
  insights: {
    eyebrow: "Insights · phase 6",
    title: "Taste, roasted and recommended",
    body: "Taste profile, roast and Watch Later move here in phase 6, plus picks drawn from your own watchlist.",
  },
} as const;

export function ComingSoon({ page }: { page: keyof typeof COPY }) {
  const { data: s } = useQuery({ queryKey: ["stats"], queryFn: api.stats });
  const c = COPY[page];
  return (
    <div className="mx-auto max-w-5xl px-6 pt-20 pb-24 lg:px-12">
      <p className="eyebrow">{c.eyebrow}</p>
      <h1 className="display mt-4 text-6xl leading-[0.95] text-fog-50 md:text-7xl">{c.title}</h1>
      <p className="mt-6 max-w-xl text-[15px] leading-relaxed text-fog-400">{c.body}</p>
      {s && page === "overview" && (
        <dl className="mt-14 grid grid-cols-2 gap-px overflow-hidden rounded-2xl border border-white/[0.06] bg-white/[0.06] md:grid-cols-4">
          {[
            ["Rated", s.rated],
            ["Watched", s.watched],
            ["On watchlist", s.watchlist],
            ["Liked", s.liked],
          ].map(([label, n]) => (
            <div key={label} className="bg-ink-900 px-6 py-7">
              <dt className="eyebrow">{label}</dt>
              <dd className="display num mt-3 text-5xl text-fog-50">{n}</dd>
            </div>
          ))}
        </dl>
      )}
      <Link to="/library" className="btn-ghost mt-12">
        Open the library <ArrowRight size={15} />
      </Link>
    </div>
  );
}
