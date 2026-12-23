import { Link } from "react-router";
import { ArrowRight } from "lucide-react";

const COPY = {
  insights: {
    eyebrow: "Insights · phase 6",
    title: "Taste, roasted and recommended",
    body: "Taste profile, roast and Watch Later move here in phase 6, plus picks drawn from your own watchlist.",
  },
} as const;

export function ComingSoon({ page }: { page: keyof typeof COPY }) {
  const c = COPY[page];
  return (
    <div className="mx-auto max-w-5xl px-6 pt-20 pb-24 lg:px-12">
      <p className="eyebrow">{c.eyebrow}</p>
      <h1 className="display mt-4 text-6xl leading-[0.95] text-fog-50 md:text-7xl">{c.title}</h1>
      <p className="mt-6 max-w-xl text-[15px] leading-relaxed text-fog-400">{c.body}</p>
      <Link to="/library" className="btn-ghost mt-12">
        Open the library <ArrowRight size={15} />
      </Link>
    </div>
  );
}
