import { createContext } from "react";
import type {
  DatasetSummary,
  HealthResponse,
  ProviderStatusResponse,
  ReadinessResponse,
  RelationshipSchema,
  SessionDetailResponse,
} from "@/types/api";

export interface SessionContextValue {
  health: HealthResponse | null;
  readiness: ReadinessResponse | null;
  session: SessionDetailResponse | null;
  loading: boolean;
  error: string | null;
  isConnected: boolean;
  datasets: DatasetSummary[];
  datasetsLoading: boolean;
  datasetsError: string | null;
  relationships: RelationshipSchema[];
  providerStatus: ProviderStatusResponse | null;
  providerStatusLoading: boolean;
  providerStatusError: string | null;
  maxUploadSizeMb: number;
  maxFilesPerSession: number;
  retry: () => Promise<void>;
  resetSession: (skipConfirm?: boolean) => Promise<void>;
  recoverExpiredSession: () => Promise<void>;
  refreshSessionData: () => Promise<void>;
  refreshProviderStatus: () => Promise<void>;
}

export const SessionContext = createContext<SessionContextValue | null>(null);
