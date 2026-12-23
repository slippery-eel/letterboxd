import { NavLink, Outlet, useLocation, useSearchParams } from "react-router";
import { BarChart3, Bookmark, Library, Sparkles } from "lucide-react";
import clsx from "clsx";
import { SyncPanel } from "./SyncPanel";

const NAV = [
  { to: "/", label: "Overview", icon: BarChart3, end: true },
  { to: "/library", label: "Library", icon: Library },
  { to: "/library?scope=watchlist", label: "Watchlist", icon: Bookmark },
  { to: "/insights", label: "Insights", icon: Sparkles },
];

export function Shell() {
  const loc = useLocation();
  const [sp] = useSearchParams();
  const isActive = (to: string, end?: boolean) => {
    const [path, query] = to.split("?");
    if (end ? loc.pathname !== path : !loc.pathname.startsWith(path)) return false;
    if (path === "/library") return query ? sp.get("scope") === "watchlist" : sp.get("scope") !== "watchlist";
    return true;
  };

  return (
    <div className="relative min-h-screen">
      {/* Ambient light leak behind everything */}
      <div aria-hidden className="pointer-events-none fixed inset-x-0 top-0 -z-10 h-[520px] bg-[radial-gradient(60%_80%_at_70%_-10%,rgba(232,181,98,0.10),transparent_70%),radial-gradient(40%_60%_at_10%_-20%,rgba(132,169,216,0.06),transparent_70%)]" />

      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 flex-col border-r border-white/[0.05] bg-ink-950/70 px-4 py-6 backdrop-blur-xl lg:flex">
        <Brand />
        <nav className="mt-10 grid gap-1">
          {NAV.map(({ to, label, icon: Icon, end }) => {
            const active = isActive(to, end);
            return (
              <NavLink
                key={label}
                to={to}
                className={clsx(
                  "group relative flex items-center gap-3 rounded-xl px-3 py-2.5 text-[14px] transition-colors",
                  active ? "bg-white/[0.05] text-fog-50" : "text-fog-400 hover:bg-white/[0.03] hover:text-fog-100",
                )}
              >
                {active && <span className="absolute inset-y-2 left-0 w-[2px] rounded-full bg-gold-400" />}
                <Icon size={17} strokeWidth={1.75} className={active ? "text-gold-400" : "text-fog-500 group-hover:text-fog-300"} />
                {label}
              </NavLink>
            );
          })}
        </nav>
        <div className="mt-auto">
          <SyncPanel />
        </div>
      </aside>

      {/* Compact top bar below lg */}
      <header className="sticky top-0 z-30 flex items-center gap-4 border-b border-white/[0.05] bg-ink-950/80 px-4 py-3 backdrop-blur-xl lg:hidden">
        <Brand compact />
        <nav className="flex gap-1 overflow-x-auto">
          {NAV.map(({ to, label, end }) => (
            <NavLink
              key={label}
              to={to}
              className={clsx("rounded-full px-3 py-1.5 text-[13px] whitespace-nowrap", isActive(to, end) ? "bg-white/[0.07] text-fog-50" : "text-fog-400")}
            >
              {label}
            </NavLink>
          ))}
        </nav>
      </header>

      <main className="lg:pl-64">
        <Outlet />
      </main>
    </div>
  );
}

function Brand({ compact }: { compact?: boolean }) {
  return (
    <NavLink to="/" className="flex items-center gap-3 px-2">
      <span className="relative grid size-8 place-items-center rounded-[10px] bg-ink-800 ring-1 ring-white/[0.08]">
        <span className="size-3 rounded-full bg-gold-400 shadow-[0_0_18px_4px_rgba(232,181,98,0.45)]" />
      </span>
      {!compact && (
        <span className="leading-none">
          <span className="display block text-[26px] text-fog-50">Reel</span>
          <span className="mt-1 block text-[11px] italic text-fog-500" style={{ fontFamily: "var(--font-display)" }}>
            a private film ledger
          </span>
        </span>
      )}
    </NavLink>
  );
}
