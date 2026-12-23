import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "motion/react";
import { Download, RefreshCw, Upload, X } from "lucide-react";
import clsx from "clsx";
import { api, ApiError, type JobSnapshot } from "../lib/api";
import { useActiveJob } from "../lib/jobs";
import { duration, relative } from "../lib/format";
import { Spinner } from "./ui";

/** Sidebar card: data freshness, sync/scrape actions, live job progress, ZIP drag-and-drop. */
export function SyncPanel() {
  const { data: stats } = useQuery({ queryKey: ["stats"], queryFn: api.stats });
  const { job, track } = useActiveJob();
  const [error, setError] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const running = job?.status === "running";

  const start = useMutation({
    mutationFn: (fn: () => Promise<JobSnapshot>) => fn(),
    onSuccess: (snap) => {
      setError(null);
      track(snap);
    },
    onError: (e) => setError(e instanceof ApiError ? e.message : String(e)),
  });

  const upload = (file: File) => start.mutate(() => api.uploadExport(file));

  // Drop an export ZIP anywhere on the page.
  const dragging = useWindowDrop((file) => {
    if (file.name.toLowerCase().endsWith(".zip")) upload(file);
    else setError("Drop the Letterboxd export .zip");
  });

  const exportedAt = stats?.last_import?.exported_at;

  return (
    <div className="surface p-4">
      <div className="flex items-baseline justify-between">
        <p className="eyebrow">Your data</p>
        {stats && stats.needs_scrape > 0 && !running && (
          <span className="num text-[11px] text-gold-400">{stats.needs_scrape} to fetch</span>
        )}
      </div>
      <p className="mt-2 text-[13px] leading-snug text-fog-400">
        {exportedAt ? <>Export from <span className="text-fog-200">{relative(exportedAt)}</span></> : "No export imported yet"}
      </p>

      <AnimatePresence mode="wait" initial={false}>
        {running && job ? (
          <motion.div key="job" initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }}>
            <JobProgress job={job} onCancel={() => api.cancelJob(job.id).then(track)} />
          </motion.div>
        ) : (
          <motion.div key="actions" className="mt-4 grid gap-2" initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }}>
            <button
              className="btn-primary w-full"
              disabled={start.isPending}
              onClick={() => start.mutate(() => api.startImport({ open_export_page: true }))}
              title="Opens Letterboxd's export page; the ZIP is imported as soon as it lands in Downloads"
            >
              <Download size={15} /> <span className="whitespace-nowrap">Sync Letterboxd</span>
            </button>
            <div className="grid grid-cols-2 gap-2">
              <button className="btn-ghost px-3 text-[13px]" onClick={() => fileInput.current?.click()} title="Or drop the export ZIP anywhere">
                <Upload size={14} /> Upload
              </button>
              <button
                className="btn-ghost px-3 text-[13px]"
                disabled={start.isPending || !stats?.needs_scrape}
                onClick={() => start.mutate(() => api.startScrape({}))}
                title="Fetch community ratings, runtime, posters and credits for films that need it"
              >
                <RefreshCw size={14} /> Fetch
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {!running && job && job.status !== "done" && (
        <p className={clsx("mt-3 text-xs leading-snug", job.status === "failed" ? "text-danger-400" : "text-fog-500")}>{job.message}</p>
      )}
      {!running && job?.status === "done" && <p className="mt-3 text-xs leading-snug text-fog-500">✓ {job.message}</p>}
      {error && <p className="mt-3 text-xs leading-snug text-danger-400">{error}</p>}

      <input
        ref={fileInput}
        type="file"
        accept=".zip"
        className="hidden"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) upload(f);
          e.target.value = "";
        }}
      />

      <AnimatePresence>
        {dragging && (
          <motion.div
            className="fixed inset-0 z-50 grid place-items-center bg-ink-950/80 backdrop-blur-sm"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
          >
            <div className="rounded-3xl border border-dashed border-gold-400/50 px-16 py-12 text-center">
              <p className="display text-4xl text-fog-50">Drop your export</p>
              <p className="mt-2 text-sm text-fog-400">letterboxd-…-utc.zip</p>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

function JobProgress({ job, onCancel }: { job: JobSnapshot; onCancel: () => void }) {
  const waiting = job.kind === "import" && !job.current;
  const pct = job.total ? Math.min(100, (job.done / job.total) * 100) : 0;
  return (
    <div className="mt-4">
      <div className="flex items-center justify-between gap-2 text-[13px]">
        <span className="flex items-center gap-2 text-fog-100">
          <Spinner className="text-gold-400" />
          {job.kind === "scrape" ? "Fetching details" : waiting ? "Waiting for export" : "Importing"}
        </span>
        <button onClick={onCancel} className="rounded-full p-1 text-fog-500 hover:bg-white/5 hover:text-fog-100" title="Cancel">
          <X size={14} />
        </button>
      </div>
      <div className="mt-3 h-1 overflow-hidden rounded-full bg-white/[0.06]">
        <motion.div
          className={clsx("h-full rounded-full bg-gradient-to-r from-gold-500 to-gold-300", waiting && "opacity-50")}
          animate={{ width: `${waiting ? 100 - pct : pct}%` }}
          transition={{ ease: "easeOut", duration: 0.6 }}
        />
      </div>
      <p className="mt-2 truncate text-xs text-fog-500">
        {waiting ? (
          <>Click <span className="text-fog-300">Export your data</span> on Letterboxd</>
        ) : job.kind === "scrape" ? (
          <>
            <span className="num text-fog-300">{job.done}/{job.total}</span>
            {job.eta_s != null && <> · {duration(job.eta_s)} left</>}
            {job.current && <> · {job.current}</>}
          </>
        ) : (
          job.message
        )}
      </p>
    </div>
  );
}

function useWindowDrop(onFile: (f: File) => void) {
  const [dragging, setDragging] = useState(false);
  const cb = useRef(onFile);
  cb.current = onFile;
  useEffect(() => {
    let depth = 0;
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
    const enter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      depth++;
      setDragging(true);
    };
    const leave = () => {
      depth = Math.max(0, depth - 1);
      if (!depth) setDragging(false);
    };
    const over = (e: DragEvent) => hasFiles(e) && e.preventDefault();
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth = 0;
      setDragging(false);
      const f = e.dataTransfer?.files?.[0];
      if (f) cb.current(f);
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragleave", leave);
    window.addEventListener("dragover", over);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("dragover", over);
      window.removeEventListener("drop", drop);
    };
  }, []);
  return dragging;
}
