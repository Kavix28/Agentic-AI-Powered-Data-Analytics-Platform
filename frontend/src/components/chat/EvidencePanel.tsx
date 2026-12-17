import { useState } from "react";
import { AlertTriangle, ChevronDown, ChevronRight, Scale } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import type { AnalyticalEvidence } from "@/types/api";

interface EvidencePanelProps {
  evidence: AnalyticalEvidence;
  warnings?: string[];
}

export function EvidencePanel({ evidence, warnings = [] }: EvidencePanelProps) {
  const [open, setOpen] = useState(false);

  const groundingWarnings = warnings.filter((w) =>
    w.toLowerCase().includes("numeric grounding"),
  );

  return (
    <div className="rounded-xl border border-border bg-card">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((prev) => !prev)}
        className="flex w-full items-center justify-between gap-2 px-3.5 py-2.5 text-left text-xs font-semibold text-foreground cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-xl"
      >
        <span className="flex items-center gap-2">
          {open ? (
            <ChevronDown className="h-4 w-4 text-muted-foreground" />
          ) : (
            <ChevronRight className="h-4 w-4 text-muted-foreground" />
          )}
          <Scale className="h-3.5 w-3.5 text-teal-600 dark:text-teal-400" />
          <span>How this was calculated</span>
        </span>
        <div className="flex items-center gap-1.5">
          {groundingWarnings.length > 0 && (
            <Badge variant="warning">Grounding Check Alert</Badge>
          )}
          {evidence.datasets_used.length > 0 && (
            <Badge variant="neutral">
              {evidence.datasets_used.join(", ")}
            </Badge>
          )}
        </div>
      </button>

      {open && (
        <div className="space-y-3 border-t border-border px-4 py-3 text-xs">
          {groundingWarnings.length > 0 && (
            <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-2.5 text-amber-800 dark:text-amber-300">
              {groundingWarnings.map((w, i) => (
                <p key={i} className="flex items-start gap-1.5 font-medium">
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                  <span>{w}</span>
                </p>
              ))}
              <p className="mt-1 text-[11px] opacity-90">
                Note: Automated numeric verification confirms literal value presence only and does not guarantee semantic correctness—verify against the Result Table and SQL above.
              </p>
            </div>
          )}

          <div>
            <p className="font-semibold text-foreground">Methodology</p>
            <p className="mt-0.5 leading-relaxed text-muted-foreground">{evidence.methodology}</p>
            {evidence.metric_definition && (
              <p className="mt-1 text-[11px] font-medium text-teal-700 dark:text-teal-300">
                Metric Definition: {evidence.metric_definition}
              </p>
            )}
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <p className="font-semibold text-foreground">Datasets Used</p>
              <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">
                {evidence.datasets_used.length > 0 ? evidence.datasets_used.join(", ") : "None"}
              </p>
            </div>
            <div>
              <p className="font-semibold text-foreground">Columns Selected</p>
              <p className="mt-0.5 font-mono text-[11px] text-muted-foreground">
                {evidence.columns_used.length > 0 ? evidence.columns_used.join(", ") : "All/Auto"}
              </p>
            </div>
            <div>
              <p className="font-semibold text-foreground">Calculations & Grouping</p>
              <p className="mt-0.5 text-muted-foreground">
                {[...evidence.calculations, ...evidence.grouping_dimensions].join(" • ") || "None"}
              </p>
            </div>
            <div>
              <p className="font-semibold text-foreground">Filters & Scope</p>
              <p className="mt-0.5 text-muted-foreground">
                {evidence.filters_applied.length > 0 ? evidence.filters_applied.join("; ") : "No extra filters"} •{" "}
                <span className="tabular-nums">{evidence.row_count_analyzed}</span> analyzed row(s)
                {evidence.truncated ? " (truncated)" : ""}
              </p>
            </div>
          </div>

          {evidence.assumptions.length > 0 && (
            <div>
              <p className="font-semibold text-foreground">Assumptions</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-muted-foreground">
                {evidence.assumptions.map((a, i) => (
                  <li key={i}>{a}</li>
                ))}
              </ul>
            </div>
          )}

          {evidence.limitations.length > 0 && (
            <div>
              <p className="font-semibold text-foreground">Limitations</p>
              <ul className="mt-1 list-disc space-y-0.5 pl-4 text-muted-foreground">
                {evidence.limitations.map((lim, i) => (
                  <li key={i}>{lim}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
