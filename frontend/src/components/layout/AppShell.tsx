import { useState, type ReactNode } from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Cpu,
  FileBarChart2,
  FileSpreadsheet,
  LayoutDashboard,
  Menu,
  MessageSquare,
  Moon,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  RefreshCw,
  Settings as SettingsIcon,
  Sun,
  X,
} from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ErrorBanner } from "@/components/common/ErrorBanner";
import { useSession } from "@/hooks/useSession";
import { useTheme } from "@/hooks/useTheme";
import { maskIdentifier } from "@/lib/format";
import { cn } from "@/lib/utils";

interface NavItem {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  phaseBadge?: string;
}

const NAV_ITEMS: NavItem[] = [
  { to: "/overview", label: "Overview", icon: LayoutDashboard },
  { to: "/analyst", label: "AI Analyst", icon: MessageSquare },
  { to: "/datasets", label: "Datasets", icon: FileSpreadsheet },
  { to: "/anomalies", label: "Anomalies", icon: AlertTriangle },
  { to: "/quality", label: "Data Quality", icon: CheckCircle2 },
  { to: "/reports", label: "Reports", icon: FileBarChart2 },
  { to: "/settings", label: "Settings", icon: SettingsIcon },
];

export function AppShell({ children }: { children: ReactNode }) {
  const { theme, toggleTheme } = useTheme();
  const {
    health,
    session,
    loading,
    error,
    isConnected,
    datasets,
    providerStatus,
    retry,
    resetSession,
  } = useSession();
  const location = useLocation();
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  const activeProviderLabel = providerStatus?.provider ?? health?.llm_provider ?? "gemini";
  const providerReady = providerStatus
    ? providerStatus.configured && providerStatus.available
    : Boolean(health?.llm_configured);

  const isNavItemActive = (to: string) => {
    if (to === "/analyst" && (location.pathname === "/" || location.pathname === "/analyst")) {
      return true;
    }
    return location.pathname === to;
  };

  const renderSidebarBody = (compact: boolean) => (
    <div className="flex h-full flex-col justify-between gap-4 p-3">
      <div className="space-y-4">
        <div className="flex items-center justify-between gap-2 px-1">
          {!compact && (
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary text-xs font-bold text-primary-foreground">
                  DL
                </div>
                <div className="min-w-0">
                  <p className="truncate text-sm font-semibold tracking-tight">DataLens AI</p>
                  <p className="truncate text-[11px] text-muted-foreground">
                    Turn Raw Data into Actionable Intelligence
                  </p>
                </div>
              </div>
            </div>
          )}
          {compact && (
            <div className="mx-auto flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-xs font-bold text-primary-foreground">
              DL
            </div>
          )}
        </div>

        <nav aria-label="Primary navigation" className="space-y-1">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = isNavItemActive(item.to);
            return (
              <NavLink
                key={item.to}
                to={item.to}
                aria-current={active ? "page" : undefined}
                onClick={() => setMobileOpen(false)}
                title={compact ? item.label : undefined}
                className={cn(
                  "flex items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  active
                    ? "bg-primary/15 text-teal-800 dark:text-teal-300 border border-primary/30"
                    : "text-muted-foreground hover:bg-muted hover:text-foreground border border-transparent",
                  compact && "justify-center px-2",
                )}
              >
                <span className="flex items-center gap-2.5 truncate">
                  <Icon className="h-4 w-4 shrink-0" />
                  {!compact && <span className="truncate">{item.label}</span>}
                </span>
                {!compact && item.to === "/datasets" && (
                  <Badge variant="neutral" className="tabular-nums text-[10px] px-1.5 py-0">
                    {datasets.length}
                  </Badge>
                )}
                {!compact && item.phaseBadge && (
                  <Badge variant="secondary" className="text-[10px] px-1.5 py-0">
                    {item.phaseBadge}
                  </Badge>
                )}
              </NavLink>
            );
          })}
        </nav>

        {!compact && (
          <div className="border-t border-border pt-3">
            <div className="flex items-center justify-between px-1 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
              <span>Uploaded Datasets</span>
              <span className="tabular-nums">{datasets.length}</span>
            </div>
            {datasets.length === 0 ? (
              <p className="mt-2 px-1 text-xs text-muted-foreground">
                No CSV files uploaded in this session.
              </p>
            ) : (
              <ul className="mt-2 max-h-44 space-y-1 overflow-y-auto pr-1">
                {datasets.map((ds) => (
                  <li key={ds.dataset_id}>
                    <NavLink
                      to={`/datasets?selected=${encodeURIComponent(ds.dataset_id)}`}
                      onClick={() => setMobileOpen(false)}
                      className="flex items-center justify-between gap-2 rounded-md px-2 py-1.5 text-xs text-foreground hover:bg-muted"
                    >
                      <span className="truncate font-medium">{ds.table_name}</span>
                      <span className="shrink-0 tabular-nums text-[11px] text-muted-foreground">
                        {ds.row_count.toLocaleString()}r
                      </span>
                    </NavLink>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>

      <div className="space-y-2 border-t border-border pt-3">
        {!compact && (
          <div className="rounded-lg border border-border bg-background/70 p-2.5 text-xs">
            <div className="flex items-center justify-between gap-1">
              <span className="flex items-center gap-1.5 font-medium text-foreground">
                <Cpu className="h-3.5 w-3.5 text-teal-600 dark:text-teal-400" />
                <span className="capitalize">{activeProviderLabel}</span>
              </span>
              <Badge variant={providerReady ? "success" : "warning"} className="text-[10px] px-1.5 py-0">
                {providerReady ? "Ready" : "Check"}
              </Badge>
            </div>
            {providerStatus?.model && (
              <p className="mt-1 truncate font-mono text-[11px] text-muted-foreground">
                {providerStatus.model}
              </p>
            )}
          </div>
        )}

        {!compact && session && (
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between rounded-md border border-border bg-muted/50 px-2.5 py-1.5 text-[11px]">
              <span className="text-muted-foreground">Session</span>
              <span
                data-testid="session-id-badge"
                title="Active isolated workspace session"
                className="font-mono text-muted-foreground"
              >
                {maskIdentifier(session.session_id)}
              </span>
            </div>
            <Button
              variant="outline"
              size="sm"
              className="w-full justify-center"
              onClick={() => void resetSession()}
            >
              <Plus className="h-3.5 w-3.5" />
              New Session
            </Button>
          </div>
        )}
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen w-full bg-background text-foreground">
      {/* Desktop collapsible sidebar */}
      <aside
        className={cn(
          "hidden shrink-0 border-r border-border bg-card transition-all duration-150 md:block",
          sidebarCollapsed ? "w-16" : "w-64",
        )}
      >
        {renderSidebarBody(sidebarCollapsed)}
      </aside>

      {/* Mobile navigation drawer */}
      {mobileOpen && (
        <div
          className="fixed inset-0 z-50 flex md:hidden"
          role="dialog"
          aria-modal="true"
          aria-label="Mobile navigation"
        >
          <div
            className="fixed inset-0 bg-slate-950/60 backdrop-blur-xs"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative z-10 flex h-full w-72 max-w-[85vw] flex-col border-r border-border bg-card shadow-xl">
            <div className="flex items-center justify-end border-b border-border p-2">
              <Button
                variant="ghost"
                size="icon"
                onClick={() => setMobileOpen(false)}
                aria-label="Close navigation menu"
              >
                <X className="h-4 w-4" />
              </Button>
            </div>
            <div className="flex-1 overflow-y-auto">{renderSidebarBody(false)}</div>
          </div>
        </div>
      )}

      {/* Main workspace column */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 border-b border-border bg-card/95 backdrop-blur-xs">
          <div className="flex h-14 items-center justify-between gap-3 px-4 sm:px-6">
            <div className="flex items-center gap-2 min-w-0">
              <Button
                variant="ghost"
                size="icon"
                className="md:hidden"
                onClick={() => setMobileOpen(true)}
                aria-label="Open navigation menu"
              >
                <Menu className="h-4 w-4" />
              </Button>

              <Button
                variant="ghost"
                size="icon"
                className="hidden md:inline-flex"
                onClick={() => setSidebarCollapsed((c) => !c)}
                aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
              >
                {sidebarCollapsed ? (
                  <PanelLeftOpen className="h-4 w-4" />
                ) : (
                  <PanelLeftClose className="h-4 w-4" />
                )}
              </Button>

              <div className="min-w-0">
                <h1 className="truncate text-sm font-semibold tracking-tight sm:text-base">
                  DataLens AI
                </h1>
              </div>
            </div>

            <div className="flex items-center gap-2 sm:gap-3">
              <div
                data-testid="backend-status-badge"
                className="flex items-center gap-2 rounded-full border border-border bg-background px-2.5 py-1 text-xs font-medium"
              >
                <Activity
                  className={cn(
                    "h-3.5 w-3.5",
                    loading
                      ? "text-amber-500"
                      : isConnected
                        ? "text-emerald-500"
                        : "text-destructive",
                  )}
                />
                <span>
                  {loading ? "Checking API..." : isConnected ? "Backend Connected" : "Backend Offline"}
                </span>
              </div>

              {health && (
                <span className="hidden rounded-md border border-border bg-muted px-2 py-1 text-[11px] text-muted-foreground lg:inline-block tabular-nums">
                  Schema v{health.schema_version} • {datasets.length} datasets
                </span>
              )}

              <Button
                variant="outline"
                size="icon"
                onClick={toggleTheme}
                aria-label="Toggle theme"
                title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
              >
                {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
              </Button>
            </div>
          </div>
        </header>

        <main className="mx-auto w-full max-w-7xl min-w-0 flex-1 p-4 sm:p-6">
          {loading ? (
            <div
              role="status"
              aria-label="Loading workspace"
              className="space-y-4 rounded-xl border border-border bg-card p-6"
            >
              <div className="h-5 w-48 animate-pulse rounded bg-muted" />
              <div className="h-4 w-80 max-w-full animate-pulse rounded bg-muted" />
              <div className="grid gap-4 pt-2 sm:grid-cols-3">
                <div className="h-24 animate-pulse rounded-lg bg-muted" />
                <div className="h-24 animate-pulse rounded-lg bg-muted" />
                <div className="h-24 animate-pulse rounded-lg bg-muted" />
              </div>
            </div>
          ) : error ? (
            <div className="space-y-4">
              <ErrorBanner
                title="Unable to reach DataLens AI Backend"
                message={error}
                onRetry={() => void retry()}
              />
              <Button variant="outline" size="sm" onClick={() => void retry()}>
                <RefreshCw className="h-3.5 w-3.5" />
                Reconnect Workspace
              </Button>
            </div>
          ) : (
            children
          )}
        </main>
      </div>
    </div>
  );
}
