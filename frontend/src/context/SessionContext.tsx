import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { SessionContext, type SessionContextValue } from "@/context/sessionContextStore";
import { formatApiError } from "@/lib/format";
import {
  ApiClientError,
  SESSION_STORAGE_KEY,
  SESSION_TOKEN_STORAGE_KEY,
  apiClient,
} from "@/services/api";
import type {
  DatasetSummary,
  HealthResponse,
  ReadinessResponse,
  RelationshipSchema,
  SessionDetailResponse,
} from "@/types/api";

interface BootstrapResult {
  health: HealthResponse;
  readiness: ReadinessResponse;
  session: SessionDetailResponse;
}

async function fetchOrCreateSession(): Promise<BootstrapResult> {
  const [health, readiness] = await Promise.all([
    apiClient.getHealth(),
    apiClient.getReadiness(),
  ]);

  const storedId = window.sessionStorage.getItem(SESSION_STORAGE_KEY);
  if (storedId) {
    try {
      const restored = await apiClient.getSession(storedId);
      return { health, readiness, session: restored };
    } catch (err) {
      if (
        err instanceof ApiClientError &&
        (err.status === 404 || err.status === 400 || err.status === 401 || err.status === 403)
      ) {
        window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
      window.sessionStorage.removeItem(SESSION_TOKEN_STORAGE_KEY);
      } else {
        throw err;
      }
    }
  }

  const created = await apiClient.createSession();
  window.sessionStorage.setItem(SESSION_STORAGE_KEY, created.session_id);
  if (created.access_token) {
    window.sessionStorage.setItem(SESSION_TOKEN_STORAGE_KEY, created.access_token);
  } else {
    window.sessionStorage.removeItem(SESSION_TOKEN_STORAGE_KEY);
  }
  return {
    health,
    readiness,
    session: {
      session_id: created.session_id,
      created_at: created.created_at,
      updated_at: created.created_at,
      expires_at: created.expires_at,
      last_active_dataset_id: null,
      dataset_count: created.dataset_count,
      message_count: created.message_count,
    },
  };
}

function SessionProviderInner({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [readiness, setReadiness] = useState<ReadinessResponse | null>(null);
  const [session, setSession] = useState<SessionDetailResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [confirmResetOpen, setConfirmResetOpen] = useState(false);

  const sessionId = session?.session_id ?? null;

  const bootstrap = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const result = await fetchOrCreateSession();
      setHealth(result.health);
      setReadiness(result.readiness);
      setSession(result.session);
    } catch (err) {
      setError(formatApiError(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    let active = true;
    fetchOrCreateSession()
      .then((result) => {
        if (!active) return;
        setHealth(result.health);
        setReadiness(result.readiness);
        setSession(result.session);
      })
      .catch((err) => {
        if (!active) return;
        setError(formatApiError(err));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const performSessionReset = useCallback(async () => {
    const currentId = session?.session_id ?? window.sessionStorage.getItem(SESSION_STORAGE_KEY);
    setConfirmResetOpen(false);
    queryClient.clear();
    if (currentId) {
      try {
        await apiClient.deleteSession(currentId);
      } catch {
        // Proceed with creating a fresh isolated session if old session expired
      }
      window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
      window.sessionStorage.removeItem(SESSION_TOKEN_STORAGE_KEY);
    }
    setSession(null);
    await bootstrap();
    toast.success("Started a new isolated session");
  }, [bootstrap, queryClient, session?.session_id]);

  const recoverExpiredSession = useCallback(async () => {
    window.sessionStorage.removeItem(SESSION_STORAGE_KEY);
    queryClient.clear();
    setSession(null);
    await bootstrap();
    toast.info("Session expired or not found. Created a new session.");
  }, [bootstrap, queryClient]);

  const datasetsQuery = useQuery({
    queryKey: ["datasets", sessionId],
    queryFn: async () => {
      if (!sessionId) return [] as DatasetSummary[];
      try {
        const res = await apiClient.listDatasets(sessionId);
        return res.datasets;
      } catch (err) {
        if (
          err instanceof ApiClientError &&
          (err.code === "SESSION_NOT_FOUND" ||
            err.code === "SESSION_EXPIRED" ||
            err.code === "INVALID_SESSION_CREDENTIAL")
        ) {
          void recoverExpiredSession();
        }
        throw err;
      }
    },
    enabled: Boolean(sessionId),
    retry: false,
  });

  const relationshipsQuery = useQuery({
    queryKey: ["relationships", sessionId],
    queryFn: async () => {
      if (!sessionId) return [] as RelationshipSchema[];
      const res = await apiClient.listRelationships(sessionId);
      return res.relationships;
    },
    enabled: Boolean(sessionId),
    retry: false,
  });

  const providerQuery = useQuery({
    queryKey: ["provider-status"],
    queryFn: () => apiClient.getProviderStatus(),
    enabled: Boolean(health),
    refetchInterval: 30_000,
    retry: false,
  });

  const datasets = useMemo(() => datasetsQuery.data ?? [], [datasetsQuery.data]);

  const resetSession = useCallback(
    async (skipConfirm = false) => {
      if (!skipConfirm && (datasets.length > 0 || (session?.message_count ?? 0) > 0)) {
        setConfirmResetOpen(true);
        return;
      }
      await performSessionReset();
    },
    [datasets.length, performSessionReset, session?.message_count],
  );

  const refreshSessionData = useCallback(async () => {
    if (!sessionId) return;
    try {
      const updatedSession = await apiClient.getSession(sessionId);
      setSession(updatedSession);
    } catch {
      // Keep UI responsive if session detail refresh fails silently
    }
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["datasets", sessionId] }),
      queryClient.invalidateQueries({ queryKey: ["relationships", sessionId] }),
      queryClient.invalidateQueries({ queryKey: ["messages", sessionId] }),
      queryClient.invalidateQueries({ queryKey: ["dashboards", sessionId] }),
      queryClient.invalidateQueries({ queryKey: ["session-quality", sessionId] }),
      queryClient.invalidateQueries({ queryKey: ["reports", sessionId] }),
      queryClient.invalidateQueries({ queryKey: ["cache-stats", sessionId] }),
    ]);
  }, [queryClient, sessionId]);

  const refreshProviderStatus = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: ["provider-status"] });
  }, [queryClient]);

  const value = useMemo<SessionContextValue>(
    () => ({
      health,
      readiness,
      session,
      loading,
      error,
      isConnected: Boolean(health && readiness?.status === "ready" && !error),
      datasets,
      datasetsLoading: datasetsQuery.isLoading,
      datasetsError: datasetsQuery.error ? formatApiError(datasetsQuery.error) : null,
      relationships: relationshipsQuery.data ?? [],
      providerStatus: providerQuery.data ?? null,
      providerStatusLoading: providerQuery.isLoading,
      providerStatusError: providerQuery.error ? formatApiError(providerQuery.error) : null,
      maxUploadSizeMb: health?.max_upload_size_mb ?? 25,
      maxFilesPerSession: health?.max_files_per_session ?? 10,
      retry: bootstrap,
      resetSession,
      recoverExpiredSession,
      refreshSessionData,
      refreshProviderStatus,
    }),
    [
      bootstrap,
      datasets,
      datasetsQuery.error,
      datasetsQuery.isLoading,
      error,
      health,
      loading,
      providerQuery.data,
      providerQuery.error,
      providerQuery.isLoading,
      readiness,
      recoverExpiredSession,
      refreshProviderStatus,
      refreshSessionData,
      relationshipsQuery.data,
      resetSession,
      session,
    ],
  );

  return (
    <SessionContext.Provider value={value}>
      {children}
      <Dialog
        open={confirmResetOpen}
        onOpenChange={setConfirmResetOpen}
        title="Start a new session?"
        description="Deleting your active session permanently removes its uploaded CSV files, schema metadata, and conversation history."
      >
        <div className="flex justify-end gap-2">
          <Button variant="outline" onClick={() => setConfirmResetOpen(false)}>
            Keep Current Session
          </Button>
          <Button variant="destructive" onClick={() => void performSessionReset()}>
            Delete & Start Fresh
          </Button>
        </div>
      </Dialog>
    </SessionContext.Provider>
  );
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            refetchOnWindowFocus: false,
            staleTime: 15_000,
          },
        },
      }),
  );

  return (
    <QueryClientProvider client={queryClient}>
      <SessionProviderInner>{children}</SessionProviderInner>
    </QueryClientProvider>
  );
}
