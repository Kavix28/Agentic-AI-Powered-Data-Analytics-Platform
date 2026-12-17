import { Sparkles } from "lucide-react";

interface SuggestedFollowUpsProps {
  suggestions: string[];
  disabled?: boolean;
  onSelect: (question: string) => void;
}

export function SuggestedFollowUps({
  suggestions,
  disabled = false,
  onSelect,
}: SuggestedFollowUpsProps) {
  if (suggestions.length === 0) return null;

  return (
    <div className="space-y-1.5 pt-1">
      <span className="flex items-center gap-1 text-[11px] font-medium text-muted-foreground">
        <Sparkles className="h-3 w-3 text-indigo-500" />
        Suggested follow-ups
      </span>
      <div className="flex flex-wrap gap-1.5">
        {suggestions.map((q) => (
          <button
            key={q}
            type="button"
            disabled={disabled}
            onClick={() => onSelect(q)}
            className="rounded-full border border-border bg-background px-3 py-1 text-xs text-foreground transition-colors hover:border-primary hover:bg-primary/10 disabled:pointer-events-none disabled:opacity-50 cursor-pointer"
          >
            {q}
          </button>
        ))}
      </div>
    </div>
  );
}
