import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, type JobSnapshot } from "./api";

/**
 * Tracks the server's active job. While one is running, follows its SSE stream for live
 * progress; when it ends, refreshes everything that may have changed.
 * Also picks up jobs started elsewhere (e.g. the CLI-less API docs) by polling slowly.
 */
export function useActiveJob() {
  const qc = useQueryClient();
  const { data: polled } = useQuery({
    queryKey: ["job", "active"],
    queryFn: api.activeJob,
    refetchInterval: (q) => (q.state.data?.status === "running" ? false : 10_000),
  });
  const [live, setLive] = useState<JobSnapshot | null>(null);
  const followed = useRef<string | null>(null);

  const job = live && polled && live.id === polled.id ? live : (polled ?? live);

  useEffect(() => {
    if (!polled || polled.status !== "running" || followed.current === polled.id) return;
    followed.current = polled.id;
    const es = new EventSource(api.jobEventsUrl(polled.id));
    const onData = (e: MessageEvent) => setLive(JSON.parse(e.data));
    es.addEventListener("progress", onData);
    es.addEventListener("end", (e) => {
      onData(e as MessageEvent);
      es.close();
      followed.current = null;
      qc.invalidateQueries();
    });
    es.onerror = () => {
      // Server restarted or connection dropped: fall back to polling.
      es.close();
      followed.current = null;
      qc.invalidateQueries({ queryKey: ["job", "active"] });
    };
    return () => {
      es.close();
      followed.current = null;
    };
  }, [polled, qc]);

  /** Call after starting a job so the hook picks it up immediately. */
  const track = (snap: JobSnapshot) => {
    setLive(snap);
    qc.setQueryData(["job", "active"], snap);
  };

  return { job, track };
}
