import { Lightbulb } from "lucide-react";

export function InsightCard({ insights }: { insights: string[] }) {
  if (insights.length === 0) return null;

  return (
    <div className="rounded-xl border border-primary/25 bg-primary/5 p-3.5">
      <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold text-teal-800 dark:text-teal-300">
        <Lightbulb className="h-4 w-4" />
        <span>Key Insights (Grounded in Query Outputs)</span>
      </div>
      <ul className="list-disc space-y-1 pl-4 text-xs leading-relaxed text-foreground">
        {insights.map((item, idx) => (
          <li key={idx}>{item}</li>
        ))}
      </ul>
    </div>
  );
}
