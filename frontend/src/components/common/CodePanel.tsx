import { useState } from "react";
import { Check, ChevronDown, ChevronRight, Code2, Copy } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

interface CodePanelProps {
  title: string;
  language: "sql" | "python";
  code: string;
  defaultOpen?: boolean;
  notice?: string;
}

const SQL_KEYWORDS = new Set([
  "SELECT",
  "FROM",
  "WHERE",
  "GROUP",
  "BY",
  "ORDER",
  "HAVING",
  "LIMIT",
  "JOIN",
  "INNER",
  "LEFT",
  "RIGHT",
  "FULL",
  "OUTER",
  "ON",
  "AS",
  "WITH",
  "AND",
  "OR",
  "NOT",
  "IN",
  "IS",
  "NULL",
  "ASC",
  "DESC",
  "DISTINCT",
  "CASE",
  "WHEN",
  "THEN",
  "ELSE",
  "END",
  "OVER",
  "PARTITION",
]);

const PYTHON_KEYWORDS = new Set([
  "import",
  "from",
  "as",
  "def",
  "return",
  "if",
  "else",
  "for",
  "in",
  "True",
  "False",
  "None",
  "and",
  "or",
  "not",
]);

const TOKEN_RE = /('[^']*'|"[^"]*"|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

function highlightLine(line: string, language: "sql" | "python") {
  const parts: React.ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  TOKEN_RE.lastIndex = 0;

  while ((match = TOKEN_RE.exec(line)) !== null) {
    if (match.index > lastIndex) {
      parts.push(line.slice(lastIndex, match.index));
    }
    const token = match[0];
    const key = `${match.index}-${token}`;
    if (token.startsWith("'") || token.startsWith('"')) {
      parts.push(
        <span key={key} className="text-emerald-600 dark:text-emerald-400">
          {token}
        </span>,
      );
    } else if (/^\d/.test(token)) {
      parts.push(
        <span key={key} className="text-amber-600 dark:text-amber-400">
          {token}
        </span>,
      );
    } else if (
      (language === "sql" && SQL_KEYWORDS.has(token.toUpperCase())) ||
      (language === "python" && PYTHON_KEYWORDS.has(token))
    ) {
      parts.push(
        <span key={key} className="font-semibold text-indigo-600 dark:text-indigo-400">
          {token}
        </span>,
      );
    } else {
      parts.push(token);
    }
    lastIndex = TOKEN_RE.lastIndex;
  }

  if (lastIndex < line.length) {
    parts.push(line.slice(lastIndex));
  }
  return parts;
}

export function CodePanel({
  title,
  language,
  code,
  defaultOpen = false,
  notice,
}: CodePanelProps) {
  const [open, setOpen] = useState(defaultOpen);
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      toast.success(`${title} copied to clipboard`);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      toast.error("Unable to access clipboard in this browser context.");
    }
  };

  return (
    <div className="min-w-0 overflow-hidden rounded-xl border border-border bg-card">
      <div className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5">
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen((prev) => !prev)}
          className="flex items-center gap-2 text-left text-xs font-semibold text-foreground cursor-pointer focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded"
        >
          {open ? <ChevronDown className="h-4 w-4 text-muted-foreground" /> : <ChevronRight className="h-4 w-4 text-muted-foreground" />}
          <Code2 className="h-3.5 w-3.5 text-teal-600 dark:text-teal-400" />
          <span>{title}</span>
          <Badge variant="neutral" className="font-mono text-[10px] uppercase">
            {language}
          </Badge>
        </button>

        <Button
          variant="ghost"
          size="sm"
          onClick={() => void handleCopy()}
          aria-label={`Copy ${title}`}
          className="h-7 px-2 text-xs"
        >
          {copied ? <Check className="h-3.5 w-3.5 text-emerald-500" /> : <Copy className="h-3.5 w-3.5" />}
          <span>{copied ? "Copied" : "Copy"}</span>
        </Button>
      </div>

      {open && (
        <div className="border-t border-border bg-muted/40 px-3.5 py-3">
          {notice && (
            <p className="mb-2 rounded-md border border-amber-500/30 bg-amber-500/10 px-2.5 py-1.5 text-[11px] font-medium text-amber-800 dark:text-amber-300">
              {notice}
            </p>
          )}
          <pre className="overflow-x-auto font-mono text-xs leading-relaxed text-foreground">
            <code>
              {code.split("\n").map((line, i) => (
                <div key={i} className="whitespace-pre">
                  {highlightLine(line, language)}
                </div>
              ))}
            </code>
          </pre>
        </div>
      )}
    </div>
  );
}
