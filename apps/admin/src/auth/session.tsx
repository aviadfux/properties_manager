// The signed-in user, shared by the app; and signing out.
import { useQueryClient } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import { signOut, type Me } from "./client";

export const ME_KEY = ["auth", "me"] as const;

export const SignedInContext = createContext<Me | null>(null);

/** The signed-in user. Only inside the app (below AuthGate). */
export function useSignedIn(): Me {
  const me = useContext(SignedInContext);
  if (!me) throw new Error("useSignedIn must be used inside AuthGate");
  return me;
}

/** Signs out, and forgets everything that was loaded for this user. */
export function useSignOut() {
  const client = useQueryClient();
  return async () => {
    try {
      await signOut();
    } finally {
      client.removeQueries({ predicate: (q) => q.queryKey[0] !== "auth" });
      client.setQueryData(ME_KEY, null);
    }
  };
}
