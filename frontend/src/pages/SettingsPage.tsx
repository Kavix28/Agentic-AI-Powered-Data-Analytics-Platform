import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  Cpu,
  Database,
  Laptop,
  Lock,
  Moon,
  RefreshCw,
  Server,
  ShieldCheck,
  Sun,
  Terminal,
  Trash2,
} from "lucide-react";
import { toast } from "sonner";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useSession } from "@/hooks/useSession";
import { useTheme, type ThemePreference } from "@/hooks/useTheme";
import { formatApiError, formatBytes, formatDateTime, maskIdentifier } from "@/lib/format";
import { apiClient } from "@/services/api";

function describeProviderMode(provider: string): { label: string; summary: string } {
  switch (provider) {
    case "ollama":
      return {
        label: "Local On-Device Processing",
        summary:
          "Prompts and schema metadata stay on your local machine / Ollama host and are never transmitted to external cloud APIs.",
      };
    case "gemini":
      return {
        label: "Cloud Processing (Google Gemini)",
        summary:
          "Uses server-configured GEMINI_API_KEY. Sends schema descriptions and verified analytical aggregates only (raw rows omitted by default).",
      };
    case "openai":
      return {
        label: "Cloud Processing (OpenAI)",
        summary:
          "Uses server-configured OPENAI_API_KEY. Sends schema descriptions and verified analytical aggregates only (raw rows omitted by default).",
      };
    case "mock":
      return {
        label: "Deterministic Demonstration / Testing Mode",
        summary:
          "Uses deterministic local heuristics (MockLLMProvider) rather than live generative AI inference; DuckDB queries and statistics remain real.",
      };
    default:
      return {
        label: "Custom / Configured Provider",
        summary: "Configured on the backend server via environment variables.",
      };
  }
}

export function SettingsPage() {
  const {
    health,
    readiness,
    session,
    providerStatus,
    providerStatusLoading,
    providerStatusError,
    refreshProviderStatus,
    resetSession,
  } = useSession();
  const queryClient = useQueryClient();
  const { themePreference, theme, setThemePreference } = useTheme();
  const sessionId = session?.session_id ?? "";
  const [clearingCache, setClearingCache] = useState(false);

  const cacheStatsQuery = useQuery({
    queryKey: ["cache-stats", sessionId],
    queryFn: () => apiClient.getCacheStats(sessionId),
    enabled: Boolean(sessionId),
    retry: false,
  });

  const handleInvalidateCache = async () => {
    if (!sessionId) return;
    setClearingCache(true);
    try {
      const res = await apiClient.invalidateCache(sessionId);
      await queryClient.invalidateQueries({ queryKey: ["cache-stats", sessionId] });
      toast.success(`Cleared ${res.invalidated_entries} cached query entry/entries.`);
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setClearingCache(false);
    }
  };

  const providerName = providerStatus?.provider ?? health?.llm_provider ?? "gemini";
  const modelName = providerStatus?.model ?? health?.llm_model ?? null;
  const configured = providerStatus ? providerStatus.configured : Boolean(health?.llm_configured);
  const available = providerStatus ? providerStatus.available : false;
  const reason = providerStatus?.reason ?? health?.llm_status_reason;
  const modeInfo = describeProviderMode(providerName);

  const themeOptions: Array<{ value: ThemePreference; label: string; icon: typeof Sun }> = [
    { value: "light", label: "Light", icon: Sun },
    { value: "dark", label: "Dark", icon: Moon },
    { value: "system", label: "System", icon: Laptop },
  ];

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-xl font-semibold tracking-tight">Settings</h2>
        <p className="text-sm text-muted-foreground">
          Inspect active LLM provider status, data privacy posture, workspace theme, and isolated session lifecycle.
        </p>
      </div>

      {providerStatusError && (
        <ErrorBanner
          title="Unable to inspect provider status"
          message={providerStatusError}
          onRetry={() => void refreshProviderStatus()}
        />
      )}

      {/* LLM Provider Card */}
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <CardTitle className="flex items-center gap-2 text-base">
                <Cpu className="h-4 w-4 text-teal-600 dark:text-teal-400" />
                LLM Provider & Privacy Status
              </CardTitle>
              <CardDescription>
                Server-configured via <code className="font-mono">.env</code> (no secrets stored or exposed in browser)
              </CardDescription>
            </div>
            <Button
              variant="outline"
              size="sm"
              disabled={providerStatusLoading}
              onClick={() => void refreshProviderStatus()}
            >
              <RefreshCw className={`h-3.5 w-3.5 ${providerStatusLoading ? "animate-spin" : ""}`} />
              Check Availability
            </Button>
          </div>
        </CardHeader>

        <CardContent className="space-y-4 text-xs">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div className="rounded-lg border border-border bg-background p-3">
              <span className="text-muted-foreground">Active Provider</span>
              <p className="mt-1 text-sm font-semibold capitalize text-foreground">{providerName}</p>
            </div>
            <div className="rounded-lg border border-border bg-background p-3">
              <span className="text-muted-foreground">Configured Model</span>
              <p className="mt-1 truncate font-mono text-xs font-semibold text-foreground">
                {modelName ?? "Not set"}
              </p>
            </div>
            <div className="rounded-lg border border-border bg-background p-3">
              <span className="text-muted-foreground">Availability</span>
              <div className="mt-1 flex items-center gap-1.5">
                <Badge variant={configured && available ? "success" : "warning"}>
                  {configured && available
                    ? "Available"
                    : configured
                      ? "Configured / Unreachable"
                      : "Not Configured"}
                </Badge>
              </div>
            </div>
            <div className="rounded-lg border border-border bg-background p-3">
              <span className="text-muted-foreground">Privacy Mode</span>
              <div className="mt-1">
                <Badge variant="secondary" className="font-mono">
                  {providerStatus?.privacy_mode ?? "cloud_metadata_only"}
                </Badge>
              </div>
            </div>
          </div>

          <div className="rounded-xl border border-border bg-muted/30 p-3.5 space-y-2">
            <div className="flex items-center gap-2 font-semibold text-foreground">
              <ShieldCheck className="h-4 w-4 text-teal-600 dark:text-teal-400" />
              <span>{modeInfo.label}</span>
            </div>
            <p className="leading-relaxed text-muted-foreground">{modeInfo.summary}</p>
            {reason && (
              <p className="rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-amber-800 dark:text-amber-300">
                Status detail: {reason}
              </p>
            )}
          </div>

          {providerName === "ollama" && (!configured || !available) && (
            <div className="rounded-xl border border-border bg-background p-3.5 space-y-2">
              <p className="flex items-center gap-1.5 font-semibold text-foreground">
                <Terminal className="h-4 w-4 text-indigo-500" />
                Local Ollama Setup Guidance
              </p>
              <p className="text-muted-foreground">
                Ensure the Ollama server is running locally and has your configured model available:
              </p>
              <pre className="overflow-x-auto rounded-lg bg-muted p-2.5 font-mono text-[11px] text-foreground">
                {`ollama serve\n# Verify configured model: ${modelName || "qwen3.5:4b"}`}
              </pre>
            </div>
          )}

          <div className="flex items-start gap-2 rounded-lg border border-border bg-background p-3 text-muted-foreground">
            <Lock className="mt-0.5 h-4 w-4 shrink-0 text-teal-600 dark:text-teal-400" />
            <p>
              API keys (<code className="font-mono">GEMINI_API_KEY</code>,{" "}
              <code className="font-mono">OPENAI_API_KEY</code>) are never stored in browser storage or editable from the frontend. To switch LLM providers or models, update <code className="font-mono">.env</code> on the backend host and restart the FastAPI server.
            </p>
          </div>
        </CardContent>
      </Card>

      {/* Theme & Session Grid */}
      <div className="grid gap-6 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Appearance & Theme</CardTitle>
            <CardDescription>
              Select explicit light/dark mode or follow your OS preference (currently {theme}).
            </CardDescription>
          </CardHeader>
          <CardContent className="flex flex-wrap gap-2">
            {themeOptions.map((opt) => {
              const Icon = opt.icon;
              const active = themePreference === opt.value;
              return (
                <Button
                  key={opt.value}
                  type="button"
                  variant={active ? "default" : "outline"}
                  size="sm"
                  onClick={() => setThemePreference(opt.value)}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {opt.label}
                </Button>
              );
            })}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Server className="h-4 w-4 text-indigo-500" />
              Active Workspace Session
            </CardTitle>
            <CardDescription>
              All uploaded CSVs, DuckDB views, and chat history are strictly isolated per session.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            {session && (
              <div className="space-y-1.5 rounded-lg border border-border bg-background p-3">
                <div className="flex items-center justify-between">
                  <span className="text-muted-foreground">Session Identifier (Masked)</span>
                  <code className="font-mono text-foreground">{maskIdentifier(session.session_id)}</code>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-muted-foreground">Expires At</span>
                  <span className="tabular-nums text-foreground">
                    {formatDateTime(session.expires_at)}
                  </span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-muted-foreground">Stored Artifacts</span>
                  <span className="tabular-nums text-foreground">
                    {session.dataset_count} dataset(s) • {session.message_count} message(s)
                  </span>
                </div>
              </div>
            )}

            {health && readiness && (
              <div className="flex items-center gap-2 text-muted-foreground">
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                <span>
                  API {health.version} ({health.environment}) • SQLite Schema v{health.schema_version}
                </span>
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2">
              <Button variant="outline" size="sm" onClick={() => void resetSession()}>
                Start New Isolated Session
              </Button>
              {sessionId && (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={clearingCache}
                  onClick={() => void handleInvalidateCache()}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Clear Query Cache
                </Button>
              )}
            </div>

            {cacheStatsQuery.data && (
              <div className="rounded-lg border border-border bg-muted/20 p-3 text-xs">
                <div className="flex items-center gap-1.5 font-semibold text-foreground">
                  <Database className="h-3.5 w-3.5 text-teal-500" />
                  Session-Scoped Analytical Query Cache
                </div>
                <div className="mt-2 grid grid-cols-2 gap-2 sm:grid-cols-4">
                  <div>
                    <span className="text-muted-foreground">Entries:</span>{" "}
                    <span className="font-mono font-semibold text-foreground">
                      {cacheStatsQuery.data.session_entries}
                    </span>
                  </div>
                  <div>
                    <span className="text-muted-foreground">Memory Used:</span>{" "}
                    <span className="font-mono font-semibold text-foreground">
                      {formatBytes(cacheStatsQuery.data.session_bytes)}
                    </span>
                  </div>
                  <div>
                    <span className="text-muted-foreground">Cache Hits:</span>{" "}
                    <span className="font-mono font-semibold text-emerald-600 dark:text-emerald-400">
                      {cacheStatsQuery.data.hits}
                    </span>
                  </div>
                  <div>
                    <span className="text-muted-foreground">Cache Misses:</span>{" "}
                    <span className="font-mono font-semibold text-foreground">
                      {cacheStatsQuery.data.misses}
                    </span>
                  </div>
                </div>
              </div>
            )}

            <p className="text-[11px] leading-relaxed text-muted-foreground">
              Session requests use the REST path identifier alongside secret bearer headers
              (<code className="font-mono">X-Session-ID</code> and SHA-256 verified{" "}
              <code className="font-mono">X-Session-Token</code>), stored strictly in browser{" "}
              <code className="font-mono">sessionStorage</code> and redacted in server logs.
            </p>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
