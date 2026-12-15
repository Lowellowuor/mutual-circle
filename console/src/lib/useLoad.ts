import { useCallback, useEffect, useRef, useState } from 'react';
import { api, messageOf } from './api';

/** Load JSON from the API. Passing null loads nothing. `reload` keeps the old data on screen. */
export function useLoad<T>(path: string | null) {
  const [state, setState] = useState<{ path: string | null; data: T | null; error: string | null }>({
    path: null,
    data: null,
    error: null,
  });
  const latest = useRef(0);

  const reload = useCallback(async () => {
    if (path === null) return;
    const ticket = ++latest.current;
    try {
      const data = await api<T>(path);
      if (ticket === latest.current) setState({ path, data, error: null });
    } catch (error) {
      if (ticket === latest.current) setState({ path, data: null, error: messageOf(error) });
    }
  }, [path]);

  useEffect(() => {
    const tickets = latest;
    // oxlint-disable-next-line react/set-state-in-effect -- state changes only after the reply
    void reload();
    return () => {
      tickets.current++;
    };
  }, [reload]);

  const current = state.path === path;
  return { data: current ? state.data : null, error: current ? state.error : null, reload };
}
