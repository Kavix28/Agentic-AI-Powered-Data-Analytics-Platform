import { useState } from "react";
import { ChevronDown, ChevronRight, Gauge } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { ExecutionMetaSchema } from "@/types/api";

export function ExecutionDetails({ meta }: { meta: ExecutionMetaSchema }) {
  const [open, setOpen] = useState(false);
  const stageEntries = Object.entries(meta.stage_durations_ms);

  return (
    <div className="rounded-xl border border-border bg-card">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full flex-wrap items-center justify-between gap-2 px-3.5 py-2 text-left text-[11px] text-muted-foreground hover:text-foreground cursor-pointer rounded-xl"
      >
        <span className="flex items-center gap-1.5 font-medium">
          {open ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}
          <Gauge className="h-3.5 w-3.5 text-indigo-500" />
          Execution Details
        </span>
        <span className="flex items-center gap-2 tabular-nums">
          {meta.cache_hit && (
            <Badge variant="success" className="text-[10px] px-1.5 py-0">
              Cache Hit{meta.cache_key_prefix ? ` (${meta.cache_key_prefix})` : ""}
            </Badge>
          )}
          <span>
            {meta.provider}
            {meta.model ? ` (${meta.model})` : ""} • {meta.total_duration_ms} ms •{" "}
            {meta.token_usage.total_tokens.toLocaleString()} tokens
          </span>
        </span>
      </button>

      {open && (
        <div className="space-y-2 border-t border-border px-3.5 py-2.5 text-[11px] text-muted-foreground">
          <div className="flex flex-wrap gap-2">
            <Badge variant={meta.status === "succeeded" ? "success" : "destructive"}>
              {meta.status}
            </Badge>
            <Badge variant="neutral" className="tabular-nums">
              SQL: {meta.sql_execution_ms} ms
            </Badge>
            <Badge variant={meta.cache_hit ? "success" : "neutral"} className="tabular-nums">
              Cache: {meta.cache_hit ? "Hit" : "Cold"}
            </Badge>
            <Badge variant="neutral" className="tabular-nums">
              SQL Retries: {meta.retry_count}
            </Badge>
            <Badge variant="neutral" className="tabular-nums">
              Validation Failures: {meta.validation_failures}
            </Badge>
            <Badge variant="neutral" className="tabular-nums">
              Prompt/Completion: {meta.token_usage.prompt_tokens}/{meta.token_usage.completion_tokens}
            </Badge>
          </div>

          {stageEntries.length > 0 && (
            <div>
              <p className="mb-1 font-semibold text-foreground">Measured LangGraph Stage Timings</p>
              <div className="flex flex-wrap gap-1.5">
                {stageEntries.map(([stage, ms]) => (
                  <span
                    key={stage}
                    className="rounded border border-border bg-muted/50 px-2 py-0.5 font-mono tabular-nums"
                  >
                    {stage}: {ms} ms
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
