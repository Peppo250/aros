import { useCallback, useEffect, useRef, useState } from 'react';

/**
 * Load data from the API.
 *
 * - `fetcher` runs whenever `key` changes (pass null to skip).
 * - `pollMs` re-runs it on an interval while > 0 (paused while the tab is hidden).
 * - `reload()` fetches again; earlier data stays visible while it loads.
 *
 * Returns { data, error, loading, reload }. `loading` is true only until the first response for `key`.
 */
export function useApi(fetcher, key, { pollMs = 0 } = {}) {
  const [state, setState] = useState({ key: undefined, data: undefined, error: null });
  const [tick, setTick] = useState(0);
  const fetcherRef = useRef(fetcher);

  useEffect(() => {
    fetcherRef.current = fetcher;
  });

  useEffect(() => {
    if (key == null) return undefined;
    let cancelled = false;
    let timer;
    const run = async () => {
      if (pollMs > 0 && typeof document !== 'undefined' && document.hidden) {
        timer = setTimeout(run, pollMs);
        return;
      }
      try {
        const data = await fetcherRef.current();
        if (!cancelled) setState({ key, data, error: null });
      } catch (error) {
        if (!cancelled) setState((prev) => ({ key, data: prev.key === key ? prev.data : undefined, error }));
      }
      if (!cancelled && pollMs > 0) timer = setTimeout(run, pollMs);
    };
    run();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [key, pollMs, tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const current = state.key === key;
  return {
    data: current ? state.data : undefined,
    error: current ? state.error : null,
    loading: key != null && !current,
    reload,
  };
}
