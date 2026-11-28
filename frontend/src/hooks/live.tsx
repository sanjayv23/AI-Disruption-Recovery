import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

interface LiveCtx { version: number; connected: boolean }
const Ctx = createContext<LiveCtx>({ version: 0, connected: false });

/** Server-sent events drive refetching. If the stream drops, fall back to polling. */
export function LiveProvider({ children }: { children: ReactNode }) {
  const [version, setVersion] = useState(0);
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    let es: EventSource | null = null;
    let poll: number | undefined;
    let retry: number | undefined;
    let closed = false;
    const startPolling = () => {
      if (poll === undefined) poll = window.setInterval(() => setVersion((v) => v + 1), 4000);
    };
    const stopPolling = () => {
      if (poll !== undefined) { window.clearInterval(poll); poll = undefined; }
    };
    const open = () => {
      if (closed) return;
      es = new EventSource("/api/events");
      es.onopen = () => { setConnected(true); stopPolling(); };
      es.onmessage = () => setVersion((v) => v + 1);
      es.onerror = () => {
        setConnected(false);
        startPolling();
        es?.close();
        retry = window.setTimeout(open, 3000);
      };
    };
    open();
    return () => { closed = true; es?.close(); stopPolling(); if (retry !== undefined) window.clearTimeout(retry); };
  }, []);

  const value = useMemo(() => ({ version, connected }), [version, connected]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useLive = () => useContext(Ctx);

export interface Resource<T> { data: T | undefined; error: string | null; loading: boolean; reload: () => void }

/** Fetch with stale-while-revalidate semantics; refetches on every live version bump. */
export function useResource<T>(fetcher: () => Promise<T>, deps: unknown[] = [], opts: { live?: boolean } = { live: true }): Resource<T> {
  const { version } = useLive();
  const [data, setData] = useState<T>();
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [tick, setTick] = useState(0);
  const fetchRef = useRef(fetcher);
  fetchRef.current = fetcher;
  const seq = useRef(0);
  const depKey = JSON.stringify(deps);
  const dataKey = useRef<string | null>(null);
  const errorKey = useRef<string | null>(null);

  const liveKey = opts.live === false ? 0 : version;
  useEffect(() => {
    const mine = ++seq.current;
    setLoading(true);
    if (dataKey.current !== depKey) setError(null);
    const t = window.setTimeout(() => {
      fetchRef.current()
        .then((d) => { if (mine === seq.current) { dataKey.current = depKey; errorKey.current = null; setData(d); setError(null); } })
        .catch((e: Error) => { if (mine === seq.current) { errorKey.current = depKey; setError(e.message); } })
        .finally(() => { if (mine === seq.current) setLoading(false); });
    }, liveKey === 0 ? 0 : 150);
    return () => window.clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [liveKey, tick, depKey]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const current = dataKey.current === depKey;
  return {
    data: current ? data : undefined,
    error: errorKey.current === depKey ? error : null,
    loading: !current || loading,
    reload,
  };
}
