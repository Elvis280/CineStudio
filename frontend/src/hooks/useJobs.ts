import { useCallback, useEffect, useRef, useState } from 'react';
import { api, VideoJobSummary } from '../api/client';

export function useJobs() {
  const [jobs, setJobs] = useState<VideoJobSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const current = useRef<AbortController | null>(null);

  const reload = useCallback(async () => {
    current.current?.abort();
    const controller = new AbortController();
    current.current = controller;
    setError(null);
    setLoading(true);
    try {
      const result = await api.listJobs(controller.signal);
      if (!Array.isArray(result)) throw new Error('The backend returned an invalid job list.');
      if (!controller.signal.aborted) setJobs(result);
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : 'Unable to load jobs.');
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => { void reload(); return () => current.current?.abort(); }, [reload]);
  return { jobs, error, loading, reload };
}
