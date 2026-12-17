import { useEffect, useState } from "react";
import { Loader2, Square } from "lucide-react";
import { Button } from "@/components/ui/button";

interface LoadingMessageProps {
  question: string;
  onCancelWait?: () => void;
}

export function LoadingMessage({ question, onCancelWait }: LoadingMessageProps) {
  const [elapsedMs, setElapsedMs] = useState(0);

  useEffect(() => {
    const start = performance.now();
    const timer = window.setInterval(() => {
      setElapsedMs(performance.now() - start);
    }, 200);
    return () => window.clearInterval(timer);
  }, [question]);

  return (
    <div
      role="status"
      aria-live="polite"
      className="rounded-xl border border-border bg-card p-4 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <Loader2 className="h-4 w-4 animate-spin text-teal-600 dark:text-teal-400" />
          <div>
            <p className="text-sm font-medium text-foreground">Analyzing your data...</p>
            <p className="text-xs text-muted-foreground tabular-nums">
              Validating analytical plan & query ({(elapsedMs / 1000).toFixed(1)}s elapsed)
            </p>
          </div>
        </div>

        {onCancelWait && (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onCancelWait}
            title="Cancels browser wait only; backend query may still finish."
          >
            <Square className="h-3 w-3" />
            Stop waiting
          </Button>
        )}
      </div>

      <div className="mt-3 space-y-2">
        <div className="h-3 w-3/4 animate-pulse rounded bg-muted" />
        <div className="h-3 w-1/2 animate-pulse rounded bg-muted" />
      </div>
    </div>
  );
}
