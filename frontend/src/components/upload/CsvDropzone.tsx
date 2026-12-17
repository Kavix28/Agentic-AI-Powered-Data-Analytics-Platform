import { useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertCircle,
  CheckCircle2,
  FileSpreadsheet,
  Loader2,
  RotateCcw,
  Sparkles,
  Trash2,
  UploadCloud,
} from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { useSession } from "@/hooks/useSession";
import { formatApiError, formatBytes } from "@/lib/format";
import { fetchBundledSampleFiles } from "@/lib/sampleData";
import { cn } from "@/lib/utils";
import { ApiClientError, apiClient } from "@/services/api";
import type { DatasetSummary, DatasetUploadResponse } from "@/types/api";

interface QueuedCsvFile {
  id: string;
  file: File;
  status: "ready" | "uploading" | "uploaded" | "error";
  errorMessage?: string;
}

function mapUploadErrorMessage(code: string | undefined, raw: string, maxMb: number): string {
  switch (code) {
    case "FILE_TOO_LARGE":
      return `File too large: exceeds the configured ${maxMb} MB per-file limit.`;
    case "DUPLICATE_DATASET":
      return `Duplicate dataset: ${raw}`;
    case "SESSION_FILE_LIMIT_REACHED":
      return `Session file limit reached: ${raw}`;
    case "INVALID_CSV":
      return raw || "Invalid or malformed CSV file.";
    default:
      return raw || "Upload failed.";
  }
}

interface CsvDropzoneProps {
  onUploadComplete?: (response: DatasetUploadResponse) => void;
  compact?: boolean;
}

export function CsvDropzone({ onUploadComplete, compact = false }: CsvDropzoneProps) {
  const navigate = useNavigate();
  const inputRef = useRef<HTMLInputElement | null>(null);
  const {
    session,
    datasets,
    maxUploadSizeMb,
    maxFilesPerSession,
    refreshSessionData,
    recoverExpiredSession,
  } = useSession();

  const [dragActive, setDragActive] = useState(false);
  const [queue, setQueue] = useState<QueuedCsvFile[]>([]);
  const [uploading, setUploading] = useState(false);
  const [loadingSample, setLoadingSample] = useState(false);
  const [lastResult, setLastResult] = useState<DatasetUploadResponse | null>(null);
  const [bannerError, setBannerError] = useState<string | null>(null);

  const validateLocalFile = (file: File): string | null => {
    if (!file.name.toLowerCase().endsWith(".csv")) {
      return "Unsupported file type: only .csv files are accepted.";
    }
    if (file.size <= 0) {
      return "Empty dataset: CSV file contains 0 bytes.";
    }
    if (file.size > maxUploadSizeMb * 1024 * 1024) {
      return `File too large: exceeds configured ${maxUploadSizeMb} MB limit (${formatBytes(file.size)}).`;
    }
    return null;
  };

  const enqueueFiles = (fileList: FileList | File[]) => {
    setBannerError(null);
    const additions: QueuedCsvFile[] = Array.from(fileList).map((file, idx) => {
      const localErr = validateLocalFile(file);
      return {
        id: `${file.name}-${file.size}-${Date.now()}-${idx}`,
        file,
        status: localErr ? "error" : "ready",
        errorMessage: localErr ?? undefined,
      };
    });
    setQueue((prev) => [...prev, ...additions]);
  };

  const handleUploadFiles = async (targets: QueuedCsvFile[]) => {
    if (!session || targets.length === 0) return;

    const validTargets = targets.filter((item) => item.status === "ready" || item.status === "error");
    const uploadable = validTargets.filter((item) => !validateLocalFile(item.file));
    if (uploadable.length === 0) {
      setBannerError("Fix invalid queue items or select at least one valid CSV file to upload.");
      return;
    }

    if (datasets.length + uploadable.length > maxFilesPerSession) {
      setBannerError(
        `Session limit is ${maxFilesPerSession} files (${datasets.length} uploaded, attempting ${uploadable.length}). Remove files or start a new session.`,
      );
      return;
    }

    setUploading(true);
    setBannerError(null);
    const uploadIds = new Set(uploadable.map((t) => t.id));
    setQueue((prev) =>
      prev.map((q) => (uploadIds.has(q.id) ? { ...q, status: "uploading", errorMessage: undefined } : q)),
    );

    try {
      const res = await apiClient.uploadDatasets(
        session.session_id,
        uploadable.map((u) => u.file),
      );

      const failedByName = new Map(res.failed.map((f) => [f.filename, f]));
      const uploadedNames = new Set(res.uploaded.map((u) => u.original_filename));

      setQueue((prev) =>
        prev.map((q) => {
          if (!uploadIds.has(q.id)) return q;
          const fail = failedByName.get(q.file.name);
          if (fail) {
            return {
              ...q,
              status: "error",
              errorMessage: mapUploadErrorMessage(fail.code, fail.message, maxUploadSizeMb),
            };
          }
          if (uploadedNames.has(q.file.name) || res.uploaded.length > 0) {
            return { ...q, status: "uploaded" };
          }
          return q;
        }),
      );

      setLastResult(res);
      await refreshSessionData();
      onUploadComplete?.(res);

      if (res.uploaded.length > 0 && res.failed.length > 0) {
        toast.warning(
          `Uploaded ${res.uploaded.length} dataset(s); ${res.failed.length} file(s) rejected.`,
        );
      } else if (res.uploaded.length > 0) {
        toast.success(`Uploaded ${res.uploaded.length} CSV dataset(s) successfully.`);
      }
    } catch (err) {
      if (
        err instanceof ApiClientError &&
        (err.code === "SESSION_NOT_FOUND" || err.code === "SESSION_EXPIRED")
      ) {
        await recoverExpiredSession();
        return;
      }
      const friendly =
        err instanceof ApiClientError
          ? mapUploadErrorMessage(err.code, formatApiError(err), maxUploadSizeMb)
          : formatApiError(err);
      setBannerError(friendly);
      setQueue((prev) =>
        prev.map((q) =>
          uploadIds.has(q.id) ? { ...q, status: "error", errorMessage: friendly } : q,
        ),
      );
      toast.error(friendly);
    } finally {
      setUploading(false);
    }
  };

  const handleTrySampleData = async () => {
    if (!session) return;
    setLoadingSample(true);
    setBannerError(null);
    try {
      const sampleFiles = await fetchBundledSampleFiles();
      const res = await apiClient.uploadDatasets(session.session_id, sampleFiles);
      setLastResult(res);
      await refreshSessionData();
      onUploadComplete?.(res);
      if (res.uploaded.length > 0) {
        toast.success(
          `Loaded ${res.uploaded.length} sample dataset(s) (sales, customers, products).`,
        );
      } else if (res.failed.length > 0) {
        setBannerError(res.failed.map((f) => `${f.filename}: ${f.message}`).join(" | "));
      }
    } catch (err) {
      const msg = formatApiError(err);
      setBannerError(msg);
      toast.error(msg);
    } finally {
      setLoadingSample(false);
    }
  };

  const readyCount = queue.filter((q) => q.status === "ready").length;
  const uploadedPreviewDatasets: DatasetSummary[] = lastResult?.uploaded ?? [];

  return (
    <Card>
      <CardHeader className={compact ? "pb-2" : undefined}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              <UploadCloud className="h-4 w-4 text-teal-600 dark:text-teal-400" />
              Upload CSV Datasets
            </CardTitle>
            <CardDescription>
              Max {maxUploadSizeMb} MB per file • Up to {maxFilesPerSession} files per session (
              {datasets.length}/{maxFilesPerSession} used)
            </CardDescription>
          </div>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            disabled={!session || uploading || loadingSample}
            onClick={() => void handleTrySampleData()}
          >
            {loadingSample ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Sparkles className="h-3.5 w-3.5" />
            )}
            Try sample data
          </Button>
        </div>
      </CardHeader>

      <CardContent className="space-y-4">
        <div
          role="region"
          aria-label="CSV file upload dropzone"
          onDragOver={(e) => {
            e.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={(e) => {
            e.preventDefault();
            setDragActive(false);
          }}
          onDrop={(e) => {
            e.preventDefault();
            setDragActive(false);
            if (e.dataTransfer.files.length > 0) {
              enqueueFiles(e.dataTransfer.files);
            }
          }}
          className={cn(
            "flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-4 py-7 text-center transition-colors",
            dragActive
              ? "border-primary bg-primary/10"
              : "border-border bg-muted/30 hover:border-primary/60",
          )}
        >
          <FileSpreadsheet className="h-7 w-7 text-teal-600 dark:text-teal-400" />
          <p className="mt-2 text-sm font-medium text-foreground">
            Drag and drop one or more CSV files here
          </p>
          <p className="mt-1 text-xs text-muted-foreground">
            UTF-8 / UTF-8 BOM / CSV delimiters validated server-side with schema inference
          </p>
          <input
            ref={inputRef}
            type="file"
            multiple
            accept=".csv,text/csv"
            aria-label="Select CSV files"
            className="sr-only"
            onChange={(e) => {
              if (e.target.files && e.target.files.length > 0) {
                enqueueFiles(e.target.files);
                e.target.value = "";
              }
            }}
          />
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="mt-3"
            onClick={() => inputRef.current?.click()}
            disabled={uploading || loadingSample}
          >
            Choose CSV Files
          </Button>
        </div>

        {(uploading || loadingSample) && (
          <div
            role="status"
            aria-live="polite"
            className="flex items-center gap-2.5 rounded-lg border border-primary/30 bg-primary/10 px-3 py-2.5 text-xs font-medium text-foreground"
          >
            <Loader2 className="h-4 w-4 animate-spin text-teal-600 dark:text-teal-400" />
            <span>
              {loadingSample
                ? "Loading bundled synthetic retail datasets (sales, customers, products)..."
                : "Validating CSV headers, inferring column types, and profiling statistics..."}
            </span>
          </div>
        )}

        {bannerError && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2.5 text-xs text-destructive"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{bannerError}</span>
          </div>
        )}

        {queue.length > 0 && (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs font-semibold text-foreground">Upload Queue ({queue.length})</p>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setQueue((prev) => prev.filter((q) => q.status !== "uploaded"))}
                >
                  Clear Uploaded
                </Button>
                <Button
                  type="button"
                  size="sm"
                  disabled={uploading || readyCount === 0}
                  onClick={() => void handleUploadFiles(queue.filter((q) => q.status === "ready"))}
                >
                  Upload {readyCount} Valid File{readyCount === 1 ? "" : "s"}
                </Button>
              </div>
            </div>

            <ul className="divide-y divide-border rounded-lg border border-border bg-background">
              {queue.map((item) => (
                <li key={item.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-xs">
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="truncate font-medium text-foreground">{item.file.name}</span>
                      <span className="shrink-0 tabular-nums text-muted-foreground">
                        ({formatBytes(item.file.size)})
                      </span>
                      {item.status === "uploaded" && <Badge variant="success">Uploaded</Badge>}
                      {item.status === "uploading" && <Badge variant="default">Uploading...</Badge>}
                      {item.status === "ready" && <Badge variant="neutral">Ready</Badge>}
                      {item.status === "error" && <Badge variant="destructive">Error</Badge>}
                    </div>
                    {item.errorMessage && (
                      <p className="mt-0.5 text-[11px] text-destructive">{item.errorMessage}</p>
                    )}
                  </div>

                  <div className="flex items-center gap-1">
                    {item.status === "error" && !validateLocalFile(item.file) && (
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        disabled={uploading}
                        onClick={() => void handleUploadFiles([item])}
                        aria-label={`Retry ${item.file.name}`}
                      >
                        <RotateCcw className="h-3.5 w-3.5" />
                        Retry
                      </Button>
                    )}
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      disabled={uploading}
                      onClick={() => setQueue((prev) => prev.filter((q) => q.id !== item.id))}
                      aria-label={`Remove ${item.file.name}`}
                    >
                      <Trash2 className="h-3.5 w-3.5 text-muted-foreground" />
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        )}

        {uploadedPreviewDatasets.length > 0 && (
          <div className="space-y-3 rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-emerald-700 dark:text-emerald-300">
                <CheckCircle2 className="h-4 w-4" />
                <span>
                  {uploadedPreviewDatasets.length} dataset(s) ready in workspace
                  {lastResult && lastResult.detected_relationships.length > 0
                    ? ` • ${lastResult.detected_relationships.length} relationship(s) detected`
                    : ""}
                </span>
              </div>
              <div className="flex flex-wrap gap-2">
                <Button size="sm" variant="outline" onClick={() => navigate("/datasets")}>
                  Inspect Schemas & Previews
                </Button>
                <Button size="sm" onClick={() => navigate("/analyst")}>
                  Ask AI Analyst
                </Button>
              </div>
            </div>

            {uploadedPreviewDatasets[0].suggested_questions.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                <span className="text-[11px] font-medium text-muted-foreground">Suggested:</span>
                {uploadedPreviewDatasets[0].suggested_questions.slice(0, 3).map((q) => (
                  <button
                    key={q}
                    type="button"
                    onClick={() => navigate(`/analyst?q=${encodeURIComponent(q)}`)}
                    className="rounded-full border border-border bg-card px-2.5 py-1 text-[11px] text-foreground hover:border-primary hover:text-teal-700 dark:hover:text-teal-300 cursor-pointer"
                  >
                    {q}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
