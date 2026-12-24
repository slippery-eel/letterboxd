export const runtime = (min: number | null | undefined) => {
  if (!min) return null;
  const h = Math.floor(min / 60);
  const m = min % 60;
  return h ? `${h}h ${m.toString().padStart(2, "0")}m` : `${m}m`;
};

export const compact = (n: number | null | undefined) =>
  n == null ? "—" : new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(n);

export const rating = (r: number | null | undefined, digits = 2) => (r == null ? "—" : r.toFixed(digits));

export const signed = (d: number | null | undefined) =>
  d == null ? "—" : `${d > 0 ? "+" : d < 0 ? "−" : "±"}${Math.abs(d).toFixed(2)}`;

export const date = (iso: string | null | undefined) =>
  iso ? new Date(iso).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" }) : "—";

export const relative = (iso: string | null | undefined) => {
  if (!iso) return "never";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  if (s < 86400 * 30) return `${Math.round(s / 86400)} days ago`;
  return date(iso);
};

export const duration = (secs: number | null | undefined) => {
  if (secs == null) return "";
  if (secs < 60) return `${secs}s`;
  const m = Math.floor(secs / 60);
  return m < 60 ? `${m}m ${secs % 60}s` : `${Math.floor(m / 60)}h ${m % 60}m`;
};

/** Diff colour: gold when you rated above the crowd, frost below. Intensity scales with size. */
/** Tone for the rating-vs-popularity gap (percentile points). */
export const gapTone = (g: number | null | undefined) => {
  if (g == null || Math.abs(g) < 20) return "text-fog-400";
  if (g > 0) return g >= 50 ? "text-gold-300" : "text-gold-400/90";
  return g <= -50 ? "text-frost-300" : "text-frost-400/90";
};

export const diffTone = (d: number | null | undefined) => {
  if (d == null || Math.abs(d) < 0.25) return "text-fog-400";
  if (d > 0) return d >= 1 ? "text-gold-300" : "text-gold-400/90";
  return d <= -1 ? "text-frost-300" : "text-frost-400/90";
};
