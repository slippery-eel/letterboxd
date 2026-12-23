import { motion } from "motion/react";
import clsx from "clsx";

/** Pill switch with a sliding gold highlight. */
export function Segmented<T extends string>({ options, value, onChange, id }: {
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
