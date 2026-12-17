import { Suspense, lazy } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { Toaster } from "sonner";
import { AppShell } from "@/components/layout/AppShell";
import { SessionProvider } from "@/context/SessionContext";

const AnalystPage = lazy(() =>
  import("@/pages/AnalystPage").then((m) => ({ default: m.AnalystPage })),
);
const OverviewPage = lazy(() =>
  import("@/pages/OverviewPage").then((m) => ({ default: m.OverviewPage })),
);
const DatasetsPage = lazy(() =>
  import("@/pages/DatasetsPage").then((m) => ({ default: m.DatasetsPage })),
);
const AnomaliesPage = lazy(() =>
  import("@/pages/AnomaliesPage").then((m) => ({ default: m.AnomaliesPage })),
);
const QualityPage = lazy(() =>
  import("@/pages/QualityPage").then((m) => ({ default: m.QualityPage })),
);
const ReportsPage = lazy(() =>
  import("@/pages/ReportsPage").then((m) => ({ default: m.ReportsPage })),
);
const SettingsPage = lazy(() =>
  import("@/pages/SettingsPage").then((m) => ({ default: m.SettingsPage })),
);

function RouteSkeleton() {
  return (
    <div role="status" aria-label="Loading view" className="space-y-4">
      <div className="h-7 w-56 animate-pulse rounded bg-muted" />
      <div className="h-44 animate-pulse rounded-xl bg-muted" />
    </div>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <SessionProvider>
        <AppShell>
          <Suspense fallback={<RouteSkeleton />}>
            <Routes>
              <Route path="/" element={<AnalystPage />} />
              <Route path="/analyst" element={<AnalystPage />} />
              <Route path="/overview" element={<OverviewPage />} />
              <Route path="/datasets" element={<DatasetsPage />} />
              <Route path="/anomalies" element={<AnomaliesPage />} />
              <Route path="/quality" element={<QualityPage />} />
              <Route path="/reports" element={<ReportsPage />} />
              <Route path="/settings" element={<SettingsPage />} />
              <Route path="*" element={<Navigate to="/analyst" replace />} />
            </Routes>
          </Suspense>
        </AppShell>
        <Toaster position="bottom-right" richColors closeButton />
      </SessionProvider>
    </BrowserRouter>
  );
}

export default App;
