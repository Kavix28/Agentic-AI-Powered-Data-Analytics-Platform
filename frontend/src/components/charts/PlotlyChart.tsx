import { useEffect, useMemo, useRef, useState } from "react";
import { Download, Maximize2 } from "lucide-react";
import type { Config, Data, Layout } from "plotly.js-dist-min";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { useTheme } from "@/hooks/useTheme";
import { validateChartSpec } from "@/lib/chartUtils";
import type { PlotlyChartSpec } from "@/types/api";

interface PlotlyCanvasProps {
  spec: PlotlyChartSpec;
  heightClass?: string;
  showInternalTitle?: boolean;
  onDownloadReady?: (fn: () => Promise<void>) => void;
}

function PlotlyCanvas({
  spec,
  heightClass = "h-80",
  showInternalTitle = false,
  onDownloadReady,
}: PlotlyCanvasProps) {
  const { theme } = useTheme();
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [renderError, setRenderError] = useState<string | null>(null);

  const themedLayout = useMemo<Partial<Layout>>(() => {
    const isDark = theme === "dark";
    const textColor = isDark ? "#f8fafc" : "#0f172a";
    const gridColor = isDark ? "#334155" : "#e2e8f0";
    const baseLayout = (spec.layout ?? {}) as Record<string, unknown>;
    const existingX =
      typeof baseLayout.xaxis === "object" && baseLayout.xaxis !== null
        ? (baseLayout.xaxis as Record<string, unknown>)
        : {};
    const existingY =
      typeof baseLayout.yaxis === "object" && baseLayout.yaxis !== null
        ? (baseLayout.yaxis as Record<string, unknown>)
        : {};

    return {
      ...(baseLayout as Partial<Layout>),
      autosize: true,
      paper_bgcolor: "rgba(0,0,0,0)",
      plot_bgcolor: "rgba(0,0,0,0)",
      font: {
        family: "Inter, system-ui, sans-serif",
        color: textColor,
        size: 12,
      },
      title: showInternalTitle
        ? {
            text: spec.title,
            x: 0.01,
            xanchor: "left",
            font: { size: 13, color: textColor },
          }
        : undefined,
      legend: {
        ...(typeof baseLayout.legend === "object" && baseLayout.legend !== null
          ? (baseLayout.legend as Record<string, unknown>)
          : {}),
        font: { color: textColor },
      },
      margin: { t: showInternalTitle ? 48 : 24, r: 20, b: 56, l: 58 },
      xaxis: {
        ...existingX,
        color: textColor,
        tickfont: { color: textColor },
        gridcolor: gridColor,
        zerolinecolor: gridColor,
        automargin: true,
      },
      yaxis: {
        ...existingY,
        color: textColor,
        tickfont: { color: textColor },
        gridcolor: gridColor,
        zerolinecolor: gridColor,
        automargin: true,
      },
    };
  }, [showInternalTitle, spec.layout, spec.title, theme]);

  useEffect(() => {
    let active = true;
    let plotlyMod: typeof import("plotly.js-dist-min") | null = null;
    const el = containerRef.current;
    if (!el) return;

    const config: Partial<Config> = {
      responsive: true,
      displaylogo: false,
      displayModeBar: "hover",
      modeBarButtonsToRemove: ["lasso2d", "select2d", "sendChartToCloud"],
    };

    void (async () => {
      try {
        const imported = await import("plotly.js-dist-min");
        if (!active || !containerRef.current) return;
        // Handle both ESM default export and CJS module shapes safely
        const mod = (
          "default" in imported && imported.default ? imported.default : imported
        ) as typeof import("plotly.js-dist-min");
        plotlyMod = mod;

        await mod.react(
          containerRef.current,
          spec.data as unknown as Data[],
          themedLayout,
          config,
        );
        setRenderError(null);

        if (onDownloadReady && containerRef.current) {
          const targetEl = containerRef.current;
          onDownloadReady(async () => {
            await mod.downloadImage(targetEl, {
              format: "png",
              width: 1200,
              height: 700,
              filename: spec.title.toLowerCase().replace(/[^a-z0-9]+/g, "_") || "datalens_chart",
            });
          });
        }
      } catch (err) {
        if (!active) return;
        setRenderError(err instanceof Error ? err.message : "Unable to render Plotly visualization.");
      }
    })();

    let observer: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      observer = new ResizeObserver(() => {
        if (containerRef.current && plotlyMod?.Plots?.resize) {
          plotlyMod.Plots.resize(containerRef.current);
        }
      });
      observer.observe(el);
    }

    return () => {
      active = false;
      observer?.disconnect();
      if (el && plotlyMod?.purge) {
        plotlyMod.purge(el);
      }
    };
  }, [onDownloadReady, spec.data, spec.title, themedLayout]);

  if (renderError) {
    return (
      <div className="rounded-lg border border-border bg-muted/40 p-4 text-xs text-muted-foreground">
        Chart preview unavailable: {renderError}
      </div>
    );
  }

  return (
    <div
      ref={containerRef}
      className={`w-full max-w-full overflow-hidden ${heightClass}`}
      data-testid="plotly-chart-canvas"
    />
  );
}

export function PlotlyChart({ spec }: { spec: PlotlyChartSpec }) {
  const validated = useMemo(() => validateChartSpec(spec), [spec]);
  const [expanded, setExpanded] = useState(false);
  const downloadFnRef = useRef<(() => Promise<void>) | null>(null);

  if (!validated) {
    return (
      <div className="rounded-xl border border-border bg-muted/30 p-4 text-xs text-muted-foreground">
        Chart specification omitted or invalid for display.
      </div>
    );
  }

  const handleDownload = async () => {
    try {
      if (downloadFnRef.current) {
        await downloadFnRef.current();
      } else {
        toast.info("Chart is still initializing for PNG export.");
      }
    } catch {
      toast.error("Unable to export PNG image in this environment.");
    }
  };

  return (
    <div className="min-w-0 overflow-hidden rounded-xl border border-border bg-card p-3.5">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <p className="truncate text-xs font-semibold text-foreground">{validated.title}</p>
          <p className="text-[11px] text-muted-foreground">
            {validated.chart_type.toUpperCase()} • {validated.point_count} data point(s) • Columns:{" "}
            {validated.source_columns.join(", ")}
          </p>
        </div>

        <div className="flex items-center gap-1.5">
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => void handleDownload()}
            aria-label={`Export PNG for ${validated.title}`}
            className="h-7 px-2 text-xs"
          >
            <Download className="h-3.5 w-3.5" />
            PNG
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => setExpanded(true)}
            aria-label={`Expand ${validated.title}`}
            className="h-7 px-2 text-xs"
          >
            <Maximize2 className="h-3.5 w-3.5" />
            Expand
          </Button>
        </div>
      </div>

      <PlotlyCanvas
        spec={validated}
        heightClass="h-72 sm:h-80"
        onDownloadReady={(fn) => {
          downloadFnRef.current = fn;
        }}
      />

      <Dialog
        open={expanded}
        onOpenChange={setExpanded}
        title={validated.title}
        description={`${validated.chart_type.toUpperCase()} chart across ${validated.source_columns.join(", ")}`}
        className="max-w-5xl"
      >
        <PlotlyCanvas spec={validated} heightClass="h-[65vh]" showInternalTitle />
      </Dialog>
    </div>
  );
}

export default PlotlyChart;
