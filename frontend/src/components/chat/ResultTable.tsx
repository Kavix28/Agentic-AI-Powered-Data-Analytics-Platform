import { useMemo, useState } from "react";
import { ArrowDownUp, Check, Copy, Download, Info } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { buildSafeTsvContent, triggerCsvDownload } from "@/lib/exportCsv";
import { formatCellValue } from "@/lib/format";

interface ResultTableProps {
  columns: string[];
  rows: Record<string, unknown>[];
  rowCountTotal?: number;
  truncated?: boolean;
  filenamePrefix?: string;
}

export function ResultTable({
  columns,
  rows,
  rowCountTotal,
  truncated = false,
  filenamePrefix = "datalens_results",
}: ResultTableProps) {
  const [sortCol, setSortCol] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<"asc" | "desc">("asc");
  const [copied, setCopied] = useState(false);

  const sortedRows = useMemo(() => {
    if (!sortCol) return rows;
    const copy = [...rows];
    copy.sort((a, b) => {
      const av = a[sortCol];
      const bv = b[sortCol];
      if (av === null || av === undefined) return 1;
      if (bv === null || bv === undefined) return -1;
      if (typeof av === "number" && typeof bv === "number") {
        return sortDir === "asc" ? av - bv : bv - av;
      }
      const cmp = String(av).localeCompare(String(bv), undefined, { numeric: true });
      return sortDir === "asc" ? cmp : -cmp;
    });
    return copy;
  }, [rows, sortCol, sortDir]);

  if (columns.length === 0 || rows.length === 0) {
    return null;
  }

  const toggleSort = (col: string) => {
    if (sortCol !== col) {
      setSortCol(col);
      setSortDir("asc");
    } else if (sortDir === "asc") {
      setSortDir("desc");
    } else {
      setSortCol(null);
    }
  };

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(buildSafeTsvContent(columns, sortedRows));
      setCopied(true);
      toast.success("Copied table rows to clipboard");
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      toast.error("Unable to copy table to clipboard.");
    }
  };

  const handleDownloadCsv = () => {
    triggerCsvDownload(`${filenamePrefix}.csv`, columns, sortedRows);
    toast.success("Downloaded formula-safe CSV results");
  };

  return (
    <div className="min-w-0 overflow-hidden rounded-xl border border-border bg-card">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-3.5 py-2.5">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="font-semibold text-foreground">Result Table</span>
          <Badge variant="neutral" className="tabular-nums">
            {rows.length} returned row(s)
            {rowCountTotal && rowCountTotal > rows.length ? ` of ${rowCountTotal}` : ""}
          </Badge>
          {truncated && (
            <Badge variant="warning" className="gap-1">
              <Info className="h-3 w-3" />
              Result truncated to query row cap
            </Badge>
          )}
          {sortCol && (
            <span className="text-[11px] text-muted-foreground">
              Sorted returned rows by <code className="font-mono">{sortCol}</code> ({sortDir})
            </span>
          )}
        </div>

        <div className="flex items-center gap-1.5">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => void handleCopy()}
            className="h-7 px-2 text-xs"
          >
            {copied ? <Check className="h-3.5 w-3.5 text-emerald-500" /> : <Copy className="h-3.5 w-3.5" />}
            {copied ? "Copied" : "Copy"}
          </Button>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={handleDownloadCsv}
            className="h-7 px-2 text-xs"
          >
            <Download className="h-3.5 w-3.5" />
            Export CSV
          </Button>
        </div>
      </div>

      <div className="max-h-80 overflow-auto">
        <table className="w-full text-left text-xs">
          <thead className="sticky top-0 z-10 bg-muted">
            <tr>
              {columns.map((col) => (
                <th key={col} className="border-b border-border px-3 py-2 font-semibold">
                  <button
                    type="button"
                    onClick={() => toggleSort(col)}
                    className="inline-flex items-center gap-1 whitespace-nowrap text-foreground hover:text-teal-600 dark:hover:text-teal-400 cursor-pointer"
                    title={`Sort returned rows by ${col}`}
                  >
                    <span>{col}</span>
                    <ArrowDownUp className="h-3 w-3 text-muted-foreground" />
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {sortedRows.map((row, rIdx) => (
              <tr key={rIdx} className="hover:bg-muted/40">
                {columns.map((col) => {
                  const val = row[col];
                  const isNull = val === null || val === undefined;
                  return (
                    <td
                      key={col}
                      className={`whitespace-nowrap px-3 py-1.5 tabular-nums ${
                        isNull
                          ? "italic text-muted-foreground"
                          : typeof val === "number"
                            ? "text-right font-mono"
                            : ""
                      }`}
                    >
                      {formatCellValue(val)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
