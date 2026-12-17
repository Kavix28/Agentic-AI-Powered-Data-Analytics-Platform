import { AlertTriangle } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { AnomalyFinding } from "@/types/api";

function severityBadgeVariant(sev: AnomalyFinding["severity"]) {
  if (sev === "high") return "destructive" as const;
  if (sev === "medium") return "warning" as const;
  return "neutral" as const;
}

export function AnomalySummary({ findings }: { findings: AnomalyFinding[] }) {
  if (findings.length === 0) return null;

  return (
    <div className="space-y-2 rounded-xl border border-border bg-card p-3.5">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-1.5 text-xs font-semibold text-foreground">
          <AlertTriangle className="h-4 w-4 text-amber-500" />
          Statistical Anomaly Findings ({findings.length})
        </span>
        <Badge variant="neutral">Statistical outliers • not necessarily errors</Badge>
      </div>

      <div className="space-y-2">
        {findings.slice(0, 8).map((item, idx) => (
          <div
            key={`${item.row_index}-${item.column_name}-${item.method}-${idx}`}
            className="rounded-lg border border-border bg-background p-2.5 text-xs"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-1.5">
                <Badge variant={severityBadgeVariant(item.severity)}>{item.severity}</Badge>
                <span className="font-mono font-semibold text-foreground">
                  {item.record_id ? `${item.record_id} (row ${item.row_index})` : `row ${item.row_index}`}
                </span>
                <span className="text-muted-foreground">•</span>
                <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-[11px]">
                  {item.column_name} = {String(item.observed_value)}
                </code>
              </div>
              <Badge variant="secondary">{item.method}</Badge>
            </div>
            <p className="mt-1.5 text-muted-foreground">{item.explanation}</p>
            <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">
              Expected: {item.expected_range} • Threshold: {item.threshold}
            </p>
          </div>
        ))}
        {findings.length > 8 && (
          <p className="text-[11px] text-muted-foreground">
            Showing top 8 of {findings.length} flagged observations.
          </p>
        )}
      </div>
    </div>
  );
}
