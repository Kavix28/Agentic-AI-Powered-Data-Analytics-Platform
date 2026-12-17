import { useContext } from "react";
import { SessionContext } from "@/context/sessionContextStore";

export function useSession() {
  const ctx = useContext(SessionContext);
  if (!ctx) {
    throw new Error("useSession must be used inside a SessionProvider");
  }
  return ctx;
}
