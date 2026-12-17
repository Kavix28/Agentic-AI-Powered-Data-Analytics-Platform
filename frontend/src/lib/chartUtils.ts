import type { ChartType, PlotlyChartSpec } from "@/types/api";

const ALLOWED_CHART_TYPES = new Set<ChartType>([
  "bar",
  "line",
  "pie",
  "scatter",
  "histogram",
  "box",
]);

const UNSAFE_URL_RE = /^(https?:|javascript:|data:)/i;

function sanitizePlotlyDict(raw: Record<string, unknown>, depth = 0): Record<string, unknown> {
  if (depth > 5) return {};
  const clean: Record<string, unknown> = {};
  for (const [key, val] of Object.entries(raw)) {
    const lower = key.toLowerCase();
    // Strip remote images, templates, or DOM event-like keys from untrusted specs
    if (lower === "images" || lower === "template" || lower.startsWith("on")) {
      continue;
    }
    if (typeof val === "function") continue;
    if (typeof val === "string" && lower.includes("url") && UNSAFE_URL_RE.test(val)) {
      continue;
    }
    if (Array.isArray(val)) {
      clean[key] = val.map((item) =>
        item && typeof item === "object" && !Array.isArray(item)
          ? sanitizePlotlyDict(item as Record<string, unknown>, depth + 1)
          : item,
      );
    } else if (val && typeof val === "object") {
      clean[key] = sanitizePlotlyDict(val as Record<string, unknown>, depth + 1);
    } else {
      clean[key] = val;
    }
  }
  return clean;
}

export function validateChartSpec(spec: PlotlyChartSpec | null | undefined): PlotlyChartSpec | null {
  if (!spec || !ALLOWED_CHART_TYPES.has(spec.chart_type)) return null;
  if (!Array.isArray(spec.data) || spec.data.length === 0) return null;
  return {
    ...spec,
    data: spec.data.map((trace) => sanitizePlotlyDict(trace)),
    layout: sanitizePlotlyDict(spec.layout ?? {}),
  };
}
