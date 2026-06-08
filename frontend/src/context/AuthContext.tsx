// OpsCanvas — Auth Context
// Google OAuth — id_token stored in memory only (no localStorage).
// Same pattern as Sourciq (Agent 2).

import {
  createContext,
  useCallback,
  useContext,
  useState,
  type ReactNode,
} from "react";

interface AuthState {
  credential: string | null;
  user:       { email: string; name: string | null; picture: string | null } | null;
}

interface AuthContextValue extends AuthState {
  signIn:  (credential: string) => void;
  signOut: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function parseJwt(token: string): Record<string, unknown> {
  try {
    return JSON.parse(atob(token.split(".")[1]));
  } catch {
    return {};
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<AuthState>({
    credential: null,
    user:       null,
  });

  const signIn = useCallback((credential: string) => {
    const payload = parseJwt(credential);
    setState({
      credential,
      user: {
        email:   (payload.email as string)   ?? "",
        name:    (payload.name as string)    ?? null,
        picture: (payload.picture as string) ?? null,
      },
    });
  }, []);

  const signOut = useCallback(() => {
    setState({ credential: null, user: null });
  }, []);

  return (
    <AuthContext.Provider value={{ ...state, signIn, signOut }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used within AuthProvider");
  return ctx;
}
