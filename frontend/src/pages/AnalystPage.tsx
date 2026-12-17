import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import {
  CheckCircle2,
  Cpu,
  Database,
  GitBranch,
  Loader2,
  MessageSquare,
  PanelRightClose,
  PanelRightOpen,
  Send,
  Sparkles,
  Upload,
} from "lucide-react";
import { toast } from "sonner";
import { ChatMessage } from "@/components/chat/ChatMessage";
import { ErrorMessage } from "@/components/chat/ErrorMessage";
import { LoadingMessage } from "@/components/chat/LoadingMessage";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useSession } from "@/hooks/useSession";
import { formatApiError } from "@/lib/format";
import { fetchBundledSampleFiles } from "@/lib/sampleData";
import { ApiClientError, apiClient } from "@/services/api";
import type { ChartType, MessageItem } from "@/types/api";

const MAX_QUESTION_CHARS = 2000;

const RETAIL_SAMPLE_QUESTIONS = [
  "Which region generated the highest revenue?",
  "Show monthly sales trends.",
  "Which products are underperforming?",
  "What are the top five customers?",
  "Detect anomalies in the dataset.",
  "Summarize this dataset.",
];

export function AnalystPage() {
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const {
    session,
    datasets,
    relationships,
    providerStatus,
    health,
    refreshSessionData,
    recoverExpiredSession,
  } = useSession();

  const sessionId = session?.session_id ?? "";
  const [draft, setDraft] = useState(() => searchParams.get("q") ?? "");
  const [rawSelectedIds, setRawSelectedIds] = useState<string[]>([]);
  const [chartPref, setChartPref] = useState<ChartType | "auto" | "none">("auto");
  const [showContextPanel, setShowContextPanel] = useState(true);
  const [isSending, setIsSending] = useState(false);
  const [pendingQuestion, setPendingQuestion] = useState<string | null>(null);
  const [lastError, setLastError] = useState<{ code?: string; message: string; question: string } | null>(
    null,
  );
  const [loadingSample, setLoadingSample] = useState(false);

  const inFlightRef = useRef(false);
  const abortControllerRef = useRef<AbortController | null>(null);
  const threadEndRef = useRef<HTMLDivElement | null>(null);

  // Clear one-time ?q=... prefill parameter from URL without cascading setState
  useEffect(() => {
    if (searchParams.has("q")) {
      setSearchParams({}, { replace: true });
    }
  }, [searchParams, setSearchParams]);

  const selectedDatasetIds = useMemo(() => {
    const valid = new Set(datasets.map((d) => d.dataset_id));
    return rawSelectedIds.filter((id) => valid.has(id));
  }, [datasets, rawSelectedIds]);

  const messagesQuery = useQuery({
    queryKey: ["messages", sessionId],
    queryFn: () => apiClient.listMessages(sessionId, 100, 0),
    enabled: Boolean(sessionId),
    retry: false,
  });

  const messages: MessageItem[] = useMemo(
    () => messagesQuery.data?.messages ?? [],
    [messagesQuery.data?.messages],
  );

  useEffect(() => {
    if (messages.length > 0 || pendingQuestion) {
      threadEndRef.current?.scrollIntoView?.({ behavior: "smooth" });
    }
  }, [messages.length, pendingQuestion]);

  const datasetSuggestions = useMemo(() => {
    const unique: string[] = [];
    const seen = new Set<string>();
    const activeSet =
      selectedDatasetIds.length > 0
        ? datasets.filter((d) => selectedDatasetIds.includes(d.dataset_id))
        : datasets;

    for (const ds of activeSet) {
      for (const q of ds.suggested_questions) {
        if (!seen.has(q)) {
          seen.add(q);
          unique.push(q);
        }
      }
    }
    return unique;
  }, [datasets, selectedDatasetIds]);

  const hasRetailSchema = useMemo(
    () =>
      datasets.some(
        (d) =>
          d.table_name === "sales" &&
          d.columns.some((c) => c.column_name === "revenue") &&
          d.columns.some((c) => c.column_name === "region"),
      ),
    [datasets],
  );

  const toggleDatasetSelection = (datasetId: string) => {
    setRawSelectedIds((prev) =>
      prev.includes(datasetId) ? prev.filter((id) => id !== datasetId) : [...prev, datasetId],
    );
  };

  const handleLoadSampleData = async () => {
    if (!sessionId) return;
    setLoadingSample(true);
    try {
      const files = await fetchBundledSampleFiles();
      await apiClient.uploadDatasets(sessionId, files);
      await refreshSessionData();
      toast.success("Loaded sample datasets (sales, customers, products).");
    } catch (err) {
      toast.error(formatApiError(err));
    } finally {
      setLoadingSample(false);
    }
  };

  const submitQuestion = async (rawText: string) => {
    const trimmed = rawText.trim();
    if (!trimmed || inFlightRef.current || !sessionId) return;
    if (datasets.length === 0) {
      toast.error("Upload at least one CSV dataset before asking analytical questions.");
      return;
    }
    if (trimmed.length > MAX_QUESTION_CHARS) {
      toast.error(`Question exceeds ${MAX_QUESTION_CHARS} characters.`);
      return;
    }

    inFlightRef.current = true;
    setIsSending(true);
    setLastError(null);
    setPendingQuestion(trimmed);

    const controller = new AbortController();
    abortControllerRef.current = controller;

    try {
      const previousAnalysisId =
        [...messages]
          .reverse()
          .find((m) => m.role === "assistant" && m.analysis_id)?.analysis_id ?? undefined;

      await apiClient.chat(
        sessionId,
        {
          question: trimmed,
          dataset_ids: selectedDatasetIds.length > 0 ? selectedDatasetIds : undefined,
          chart_preference: chartPref,
          previous_analysis_id: previousAnalysisId,
        },
        controller.signal,
      );

      setDraft("");
      await queryClient.invalidateQueries({ queryKey: ["messages", sessionId] });
      await refreshSessionData();
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        setLastError({
          code: "REQUEST_ABORTED",
          message: "Stopped waiting for response in browser.",
          question: trimmed,
        });
        // Preserve draft for manual resend
        setDraft(trimmed);
        return;
      }
      if (
        err instanceof ApiClientError &&
        (err.code === "SESSION_NOT_FOUND" || err.code === "SESSION_EXPIRED")
      ) {
        await recoverExpiredSession();
        return;
      }

      // Restore user's draft on recoverable errors so nothing is lost
      setDraft(trimmed);
      setLastError({
        code: err instanceof ApiClientError ? err.code : undefined,
        message: formatApiError(err),
        question: trimmed,
      });
    } finally {
      inFlightRef.current = false;
      abortControllerRef.current = null;
      setIsSending(false);
      setPendingQuestion(null);
    }
  };

  const handleStopWaiting = () => {
    abortControllerRef.current?.abort();
  };

  const activeProviderName = providerStatus?.provider ?? health?.llm_provider ?? "gemini";
  const providerAvailable = providerStatus
    ? providerStatus.configured && providerStatus.available
    : Boolean(health?.llm_configured);

  return (
    <div className="space-y-4">
      {/* Top workspace bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold tracking-tight">AI Analyst</h2>
          <p className="text-sm text-muted-foreground">
            Ask natural language questions backed by validated DuckDB SQL, Plotly charts, anomalies, and analytical evidence.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Badge variant={providerAvailable ? "success" : "warning"} className="gap-1.5">
            <Cpu className="h-3 w-3" />
            <span className="capitalize">{activeProviderName}</span>
            {providerStatus?.model ? ` (${providerStatus.model})` : ""}
          </Badge>

          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setShowContextPanel((v) => !v)}
            aria-label={showContextPanel ? "Hide context panel" : "Show context panel"}
          >
            {showContextPanel ? (
              <PanelRightClose className="h-3.5 w-3.5" />
            ) : (
              <PanelRightOpen className="h-3.5 w-3.5" />
            )}
            <span className="hidden sm:inline">Context</span>
          </Button>
        </div>
      </div>

      {messagesQuery.error && (
        <ErrorBanner
          title="Unable to load conversation history"
          message={formatApiError(messagesQuery.error)}
          onRetry={() => void messagesQuery.refetch()}
        />
      )}

      <div className="grid gap-5 lg:grid-cols-12">
        {/* Main conversation pane */}
        <div className={showContextPanel ? "min-w-0 space-y-4 lg:col-span-8" : "min-w-0 space-y-4 lg:col-span-12"}>
          <div className="min-h-[400px] min-w-0 space-y-4 rounded-xl border border-border bg-card/40 p-4">
            {messagesQuery.isLoading ? (
              <div className="space-y-3" role="status" aria-label="Loading conversation history">
                <div className="h-12 w-2/3 animate-pulse rounded-xl bg-muted" />
                <div className="h-36 animate-pulse rounded-xl bg-muted" />
              </div>
            ) : messages.length === 0 && !pendingQuestion ? (
              <div className="flex flex-col items-center justify-center py-8 text-center">
                <div className="flex h-12 w-12 items-center justify-center rounded-full border border-border bg-card text-teal-600 dark:text-teal-400">
                  <MessageSquare className="h-5 w-5" />
                </div>
                <h3 className="mt-3 text-base font-semibold text-foreground">
                  Ask anything about your data.
                </h3>
                <p className="mt-1 max-w-md text-xs leading-relaxed text-muted-foreground">
                  {datasets.length === 0
                    ? "Upload a CSV file or load the bundled retail datasets to run grounded SQL queries, Plotly charts, and anomaly detection."
                    : "Select a suggested analytical question below or ask your own natural language question."}
                </p>

                {datasets.length === 0 ? (
                  <div className="mt-4 flex flex-wrap justify-center gap-2">
                    <Button
                      type="button"
                      variant="secondary"
                      size="sm"
                      disabled={loadingSample}
                      onClick={() => void handleLoadSampleData()}
                    >
                      {loadingSample ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <Sparkles className="h-3.5 w-3.5" />
                      )}
                      Try sample data
                    </Button>
                    <Link
                      to="/datasets"
                      className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-card px-3 text-xs font-medium text-foreground hover:bg-muted"
                    >
                      <Upload className="h-3.5 w-3.5" />
                      Upload CSV Files
                    </Link>
                  </div>
                ) : (
                  <div className="mt-5 w-full max-w-2xl space-y-3 text-left">
                    {datasetSuggestions.length > 0 && (
                      <div className="space-y-1.5">
                        <p className="text-center text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                          Dataset Questions
                        </p>
                        <div className="flex flex-wrap justify-center gap-2">
                          {datasetSuggestions.slice(0, 6).map((q) => (
                            <button
                              key={q}
                              type="button"
                              disabled={isSending}
                              onClick={() => void submitQuestion(q)}
                              className="rounded-full border border-border bg-card px-3 py-1.5 text-xs text-foreground transition-colors hover:border-primary hover:bg-primary/10 cursor-pointer"
                            >
                              {q}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    <div className="space-y-1.5">
                      <p className="text-center text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                        {hasRetailSchema
                          ? "Official Retail Analytical Examples"
                          : "Example Retail Prompts (Best suited for bundled sample data)"}
                      </p>
                      <div className="flex flex-wrap justify-center gap-2">
                        {RETAIL_SAMPLE_QUESTIONS.map((q) => (
                          <button
                            key={q}
                            type="button"
                            disabled={isSending}
                            onClick={() => void submitQuestion(q)}
                            className="rounded-full border border-border bg-background px-3 py-1.5 text-xs text-muted-foreground transition-colors hover:border-primary hover:text-foreground cursor-pointer"
                          >
                            {q}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="space-y-4">
                {messages.map((msg) => (
                  <ChatMessage
                    key={msg.message_id}
                    message={msg}
                    disableFollowUps={isSending}
                    onSelectFollowUp={(q) => void submitQuestion(q)}
                  />
                ))}

                {pendingQuestion && (
                  <div className="space-y-3">
                    <div className="flex justify-end">
                      <div className="max-w-2xl rounded-2xl rounded-br-xs border border-primary/30 bg-primary/15 px-4 py-2.5 text-sm text-foreground">
                        {pendingQuestion}
                      </div>
                    </div>
                    <LoadingMessage question={pendingQuestion} onCancelWait={handleStopWaiting} />
                  </div>
                )}
              </div>
            )}
            <div ref={threadEndRef} />
          </div>

          {lastError && (
            <ErrorMessage
              code={lastError.code}
              message={lastError.message}
              onRetry={() => void submitQuestion(lastError.question)}
            />
          )}

          {/* Question composer */}
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void submitQuestion(draft);
            }}
            className="rounded-xl border border-border bg-card p-3.5 shadow-xs space-y-3"
          >
            {datasets.length === 0 && (
              <p className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
                Upload at least one CSV dataset (or click{" "}
                <button
                  type="button"
                  onClick={() => void handleLoadSampleData()}
                  className="font-semibold underline cursor-pointer"
                >
                  Try sample data
                </button>
                ) before submitting analytical queries.
              </p>
            )}

            <label htmlFor="analyst-question-input" className="sr-only">
              Ask a question about your datasets
            </label>
            <textarea
              id="analyst-question-input"
              rows={3}
              maxLength={MAX_QUESTION_CHARS}
              disabled={isSending}
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void submitQuestion(draft);
                }
              }}
              placeholder={
                datasets.length === 0
                  ? "Upload a CSV dataset to start analyzing..."
                  : "Ask a business or statistical question... (Enter to send, Shift+Enter for new line)"
              }
              className="w-full resize-none rounded-lg border border-border bg-background px-3 py-2.5 text-sm text-foreground placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60"
            />

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2 text-xs">
                <label htmlFor="chart-pref-select" className="text-muted-foreground font-medium">
                  Chart:
                </label>
                <select
                  id="chart-pref-select"
                  value={chartPref}
                  disabled={isSending}
                  onChange={(e) => setChartPref(e.target.value as ChartType | "auto" | "none")}
                  className="h-8 rounded-lg border border-border bg-background px-2 text-xs text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <option value="auto">Auto select</option>
                  <option value="bar">Bar chart</option>
                  <option value="line">Line chart</option>
                  <option value="pie">Pie chart</option>
                  <option value="scatter">Scatter plot</option>
                  <option value="none">No chart</option>
                </select>
                <span className="tabular-nums text-[11px] text-muted-foreground">
                  {draft.length}/{MAX_QUESTION_CHARS}
                </span>
              </div>

              <Button
                type="submit"
                disabled={isSending || datasets.length === 0 || draft.trim().length === 0}
              >
                {isSending ? (
                  <Loader2 className="h-4 w-4 animate-spin" />
                ) : (
                  <Send className="h-4 w-4" />
                )}
                {isSending ? "Analyzing..." : "Ask Analyst"}
              </Button>
            </div>
          </form>
        </div>

        {/* Right Analytical Context Panel */}
        {showContextPanel && (
          <aside aria-label="Analytical context" className="min-w-0 space-y-4 lg:col-span-4">
            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-sm">
                  <Database className="h-4 w-4 text-teal-600 dark:text-teal-400" />
                  Dataset Scope
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2.5 text-xs">
                {datasets.length === 0 ? (
                  <p className="text-muted-foreground">No datasets in session.</p>
                ) : (
                  <>
                    <p className="text-muted-foreground">
                      {selectedDatasetIds.length === 0
                        ? "Agent auto-selects across all uploaded session datasets."
                        : `Scoped strictly to ${selectedDatasetIds.length} selected dataset(s).`}
                    </p>
                    <div className="space-y-1.5">
                      {datasets.map((ds) => {
                        const checked = selectedDatasetIds.includes(ds.dataset_id);
                        return (
                          <label
                            key={ds.dataset_id}
                            className="flex cursor-pointer items-center justify-between gap-2 rounded-lg border border-border bg-background px-2.5 py-2 hover:border-primary/50"
                          >
                            <span className="flex items-center gap-2 min-w-0">
                              <input
                                type="checkbox"
                                checked={checked}
                                onChange={() => toggleDatasetSelection(ds.dataset_id)}
                                className="h-3.5 w-3.5 accent-teal-600"
                              />
                              <span className="truncate font-mono font-medium text-foreground">
                                {ds.table_name}
                              </span>
                            </span>
                            <span className="shrink-0 tabular-nums text-muted-foreground">
                              {ds.row_count.toLocaleString()}r
                            </span>
                          </label>
                        );
                      })}
                    </div>
                  </>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader className="pb-2">
                <CardTitle className="flex items-center gap-2 text-sm">
                  <GitBranch className="h-4 w-4 text-indigo-500" />
                  Join Relationships ({relationships.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-xs">
                {relationships.length === 0 ? (
                  <p className="text-muted-foreground">No candidate or confirmed joins detected.</p>
                ) : (
                  <ul className="space-y-1.5">
                    {relationships.map((rel) => (
                      <li
                        key={rel.relationship_id}
                        className="flex items-center justify-between gap-2 rounded-lg border border-border bg-background px-2.5 py-1.5"
                      >
                        <span className="truncate font-mono text-[11px]">
                          {rel.left_table}.{rel.left_column} = {rel.right_table}.{rel.right_column}
                        </span>
                        <Badge variant={rel.confirmed ? "success" : "warning"} className="text-[10px]">
                          {rel.confirmed ? (
                            <span className="inline-flex items-center gap-1">
                              <CheckCircle2 className="h-2.5 w-2.5" />
                              OK
                            </span>
                          ) : (
                            rel.cardinality
                          )}
                        </Badge>
                      </li>
                    ))}
                  </ul>
                )}
              </CardContent>
            </Card>
          </aside>
        )}
      </div>
    </div>
  );
}
