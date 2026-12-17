import { Suspense, lazy } from "react";
import { AlertTriangle, Ban, Bot, Info } from "lucide-react";
import { CodePanel } from "@/components/common/CodePanel";
import { SafeMarkdown } from "@/components/common/SafeMarkdown";
import { AnomalySummary } from "@/components/chat/AnomalySummary";
import { EvidencePanel } from "@/components/chat/EvidencePanel";
import { ExecutionDetails } from "@/components/chat/ExecutionDetails";
import { InsightCard } from "@/components/chat/InsightCard";
import { ResultTable } from "@/components/chat/ResultTable";
import { SuggestedFollowUps } from "@/components/chat/SuggestedFollowUps";
import { Badge } from "@/components/ui/badge";
import type { ChatAnalysisResponse } from "@/types/api";

const LazyPlotlyChart = lazy(() => import("@/components/charts/PlotlyChart"));

interface AssistantResponseProps {
  response: ChatAnalysisResponse;
  onSelectFollowUp?: (question: string) => void;
  disableFollowUps?: boolean;
}

export function AssistantResponse({
  response,
  onSelectFollowUp,
  disableFollowUps = false,
}: AssistantResponseProps) {
  const nonGroundingWarnings = response.warnings.filter(
    (w) => !w.toLowerCase().includes("numeric grounding"),
  );
  const pandasUnavailableNote =
    response.sql && !response.pandas_code
      ? response.warnings.find((w) => w.toLowerCase().includes("pandas")) ??
        "Equivalent Pandas reference snippet unavailable for this SQL query; refer to executed DuckDB SQL."
      : null;

  return (
    <div className="min-w-0 space-y-3 rounded-xl border border-border bg-card p-4 shadow-xs">
      {/* Header badge row */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <div className="flex h-6 w-6 items-center justify-center rounded-md bg-primary/15 text-teal-700 dark:text-teal-300">
            <Bot className="h-3.5 w-3.5" />
          </div>
          <span className="text-xs font-semibold text-foreground">DataLens AI Analyst</span>
          <Badge variant="neutral">{response.intent.replace(/_/g, " ")}</Badge>
        </div>
        {response.invalidated && (
          <Badge variant="warning" className="gap-1">
            <Ban className="h-3 w-3" />
            Stale — source dataset deleted
          </Badge>
        )}
      </div>

      {response.invalidated && (
        <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-300">
          One or more datasets referenced by this analysis were later deleted. Figures below reflect the preserved historical snapshot.
        </div>
      )}

      {/* 1. Direct answer */}
      <SafeMarkdown content={response.answer} className="text-sm text-foreground" />

      {/* 2. Important business insights */}
      <InsightCard insights={response.insights} />

      {/* 3. Visualizations (lazy loaded) */}
      {response.charts.length > 0 && (
        <div className="min-w-0 space-y-3">
          {response.charts.map((chart, idx) => (
            <Suspense
              key={`${response.analysis_id}-chart-${idx}`}
              fallback={
                <div className="h-72 animate-pulse rounded-xl border border-border bg-muted/50 p-4 text-xs text-muted-foreground">
                  Loading Plotly visualization...
                </div>
              }
            >
              <LazyPlotlyChart spec={chart} />
            </Suspense>
          ))}
        </div>
      )}

      {/* Anomaly findings when present */}
      <AnomalySummary findings={response.anomalies} />

      {/* 4. Supporting result table */}
      <ResultTable
        columns={response.table_columns}
        rows={response.table_rows}
        rowCountTotal={response.row_count_total}
        truncated={response.truncated}
        filenamePrefix={`datalens_${response.analysis_id}`}
      />

      {/* 5. Expandable SQL & Pandas code panels */}
      {response.sql && (
        <CodePanel
          title="Validated DuckDB SQL"
          language="sql"
          code={response.sql}
          defaultOpen={response.intent === "sql_generation"}
        />
      )}

      {response.pandas_code ? (
        <CodePanel
          title="Equivalent Pandas Reference"
          language="python"
          code={response.pandas_code}
          notice="Reference code for reproducing this analysis. Not executed by DataLens AI."
        />
      ) : (
        pandasUnavailableNote && (
          <p className="flex items-start gap-1.5 rounded-lg border border-border bg-muted/40 px-3 py-2 text-xs text-muted-foreground">
            <Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>{pandasUnavailableNote}</span>
          </p>
        )
      )}

      {/* 6. Evidence & methodology */}
      <EvidencePanel evidence={response.evidence} warnings={response.warnings} />

      {/* 7. Warnings & execution details */}
      {nonGroundingWarnings.length > 0 && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-xs text-amber-800 dark:text-amber-300">
          {nonGroundingWarnings.map((w, i) => (
            <p key={i} className="flex items-start gap-1.5">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>{w}</span>
            </p>
          ))}
        </div>
      )}

      <ExecutionDetails meta={response.execution_meta} />

      {/* 8. Suggested follow-up questions */}
      {onSelectFollowUp && (
        <SuggestedFollowUps
          suggestions={response.follow_up_suggestions}
          disabled={disableFollowUps}
          onSelect={onSelectFollowUp}
        />
      )}
    </div>
  );
}
