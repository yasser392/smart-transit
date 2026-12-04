import { useCallback, useEffect, useRef, useState } from "react";

/** Calls `load` now and every `intervalMs`, pausing while the tab is hidden. */
export function usePoll<T>(load: () => Promise<T>, intervalMs: number) {
  const [data, setData] = useState<T | null>(null);
  const [failed, setFailed] = useState(false);
  const loadRef = useRef(load);
  loadRef.current = load;

  const refresh = useCallback(async () => {
    try {
      setData(await loadRef.current());
      setFailed(false);
    } catch {
      setFailed(true); // keep the last good data on screen
    }
  }, []);

  useEffect(() => {
    refresh();
    const id = window.setInterval(() => {
      if (document.visibilityState === "visible") refresh();
    }, intervalMs);
    return () => window.clearInterval(id);
  }, [refresh, intervalMs]);

  return { data, failed, refresh };
}
