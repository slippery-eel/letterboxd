import * as Popover from "@radix-ui/react-popover";
import { Command } from "cmdk";
import { Check, ChevronDown } from "lucide-react";
import clsx from "clsx";
import type { ReactNode } from "react";

export interface MultiOption {
  value: string;
  label?: string;
  count?: number;
}

/** Filter chip that opens a searchable checklist. */
export function MultiSelect({
  label,
  icon,
  options,
  selected,
  onChange,
  searchable = true,
  width = 280,
}: {
  label: string;
  icon?: ReactNode;
  options: MultiOption[];
  selected: string[];
  onChange: (next: string[]) => void;
  searchable?: boolean;
  width?: number;
}) {
  const toggle = (v: string) => onChange(selected.includes(v) ? selected.filter((x) => x !== v) : [...selected, v]);
  const optLabel = (v: string) => options.find((o) => o.value === v)?.label ?? v;
  const summary = selected.length === 0 ? null : selected.length === 1 ? optLabel(selected[0]) : `${selected.length}`;

  return (
    <Popover.Root>
      <Popover.Trigger className="chip" data-active={selected.length > 0}>
        {icon}
        <span>{label}</span>
        {summary && <span className="max-w-32 truncate font-medium text-gold-200">· {summary}</span>}
        <ChevronDown size={13} className="opacity-60" />
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="start"
          sideOffset={8}
          style={{ width }}
          className="z-50 overflow-hidden rounded-2xl border border-white/[0.08] bg-ink-850 shadow-2xl shadow-black/70 data-[state=open]:animate-[pop_180ms_var(--ease-out-expo)]"
        >
          <Command loop>
            {searchable && (
              <Command.Input
                placeholder={`Search ${label.toLowerCase()}…`}
                className="w-full border-b border-white/[0.06] bg-transparent px-4 py-3 text-sm text-fog-100 outline-none placeholder:text-fog-600"
              />
            )}
            <Command.List className="max-h-72 overflow-y-auto p-1.5">
              <Command.Empty className="px-3 py-6 text-center text-sm text-fog-500">Nothing matches</Command.Empty>
              {options.map((o) => {
                const on = selected.includes(o.value);
                return (
                  <Command.Item
                    key={o.value}
                    value={`${o.label ?? o.value}`}
                    onSelect={() => toggle(o.value)}
                    className="flex cursor-pointer items-center gap-3 rounded-lg px-2.5 py-2 text-[13px] text-fog-300 data-[selected=true]:bg-white/[0.06] data-[selected=true]:text-fog-50"
                  >
                    <span
                      className={clsx(
                        "grid size-4 shrink-0 place-items-center rounded-[5px] border transition-colors",
                        on ? "border-gold-400 bg-gold-400 text-ink-950" : "border-white/15",
                      )}
                    >
                      {on && <Check size={11} strokeWidth={3} />}
                    </span>
                    <span className="flex-1 truncate">{o.label ?? o.value}</span>
                    {o.count != null && <span className="num text-[11px] text-fog-600">{o.count}</span>}
                  </Command.Item>
                );
              })}
            </Command.List>
          </Command>
          {selected.length > 0 && (
            <button
              onClick={() => onChange([])}
              className="w-full border-t border-white/[0.06] px-4 py-2.5 text-left text-xs text-fog-500 hover:text-fog-100"
            >
              Clear {label.toLowerCase()}
            </button>
          )}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

/** Single-choice popover list (sort, runtime). */
export function SingleSelect<T extends string>({
  label,
  icon,
  value,
  options,
  onChange,
  active,
}: {
  label: ReactNode;
  icon?: ReactNode;
  value: T | null;
  options: { value: T; label: string }[];
  onChange: (v: T | null) => void;
  active?: boolean;
}) {
  return (
    <Popover.Root>
      <Popover.Trigger className="chip" data-active={active ?? value != null}>
        {icon}
        {label}
        <ChevronDown size={13} className="opacity-60" />
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          align="start"
          sideOffset={8}
          className="z-50 min-w-52 rounded-2xl border border-white/[0.08] bg-ink-850 p-1.5 shadow-2xl shadow-black/70 data-[state=open]:animate-[pop_180ms_var(--ease-out-expo)]"
        >
          {options.map((o) => (
            <Popover.Close
              key={o.value}
              onClick={() => onChange(o.value === value && active === undefined ? null : o.value)}
              className={clsx(
                "flex w-full items-center justify-between gap-6 rounded-lg px-3 py-2 text-left text-[13px] hover:bg-white/[0.06]",
                o.value === value ? "text-gold-200" : "text-fog-300",
              )}
            >
              {o.label}
              {o.value === value && <Check size={13} />}
            </Popover.Close>
          ))}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
