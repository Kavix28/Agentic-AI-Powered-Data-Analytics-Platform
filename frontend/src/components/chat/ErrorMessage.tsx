import { AlertCircle, RefreshCw, Settings } from "lucide-react";
import { Link } from "react-router-dom";
import { Button } from "@/components/ui/button";

interface ErrorMessageProps {
  code?: string;
  message: string;
  onRetry?: () => void;
}

function getRecoveryHint(code?: string): string | null {
  switch (code) {
    case "LLM_PROVIDER_NOT_CONFIGURED":
      return "Configure LLM_PROVIDER credentials in .env or verify Ollama settings in Settings.";
    case "LLM_PROVIDER_UNAVAILABLE":
      return "Ensure the configured provider (or local `ollama serve`) is running and reachable.";
    case "LLM_TIMEOUT":
      return "The model request exceeded the timeout window. Try scoping to fewer datasets or retrying.";
    case "LLM_RATE_LIMITED":
      return "Upstream provider quota temporarily limited. Wait briefly before retrying.";
    case "LLM_INVALID_OUTPUT":
      return "The model emitted invalid structured output. Retrying often resolves formatting drift.";
    case "REQUEST_ABORTED":
      return "Client stopped waiting for this request; any in-flight backend query is independent.";
    default:
      return null;
  }
}

export function ErrorMessage({ code, message, onRetry }: ErrorMessageProps) {
  const hint = getRecoveryHint(code);
  const showSettingsLink =
    code === "LLM_PROVIDER_NOT_CONFIGURED" ||
    code === "LLM_PROVIDER_UNAVAILABLE" ||
    code === "LLM_INVALID_CREDENTIALS";

  return (
    <div
      role="alert"
      className="rounded-xl border border-destructive/40 bg-destructive/10 p-4 text-destructive"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-2.5">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div className="space-y-1">
            <p className="text-sm font-semibold">Analysis request failed</p>
            <p className="text-xs leading-relaxed opacity-95">{message}</p>
            {hint && <p className="text-xs opacity-85">{hint}</p>}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {showSettingsLink && (
            <Link
              to="/settings"
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-border bg-card px-3 text-xs font-medium text-foreground hover:bg-muted"
            >
              <Settings className="h-3.5 w-3.5" />
              Settings
            </Link>
          )}
          {onRetry && (
            <Button type="button" variant="outline" size="sm" onClick={onRetry}>
              <RefreshCw className="h-3.5 w-3.5" />
              Retry Question
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}
