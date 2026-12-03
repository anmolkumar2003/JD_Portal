"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useMemo, type ReactNode } from "react";

import { api, refreshSession } from "@/lib/api";
import type { ChangePasswordInput, LoginRequest, User } from "@/types/api";

const SESSION_KEY = ["auth", "session"] as const;

interface AuthContextValue {
  user: User | null;
  isLoading: boolean;
  /** True when session restore failed for a non-auth reason (network/proxy), not a confirmed logout. */
  isSessionError: boolean;
  retrySession: () => void;
  login: (credentials: LoginRequest) => Promise<User>;
  logout: () => Promise<void>;
  changePassword: (input: ChangePasswordInput) => Promise<User>;
  isLoggingOut: boolean;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();

  // On first load, restore the session from the refresh cookie.
  const session = useQuery({
    queryKey: SESSION_KEY,
    queryFn: async () => (await refreshSession())?.user ?? null,
    staleTime: Infinity,
    // One retry covers a transient proxy blip; 401 from refreshSession returns null (no throw).
    retry: 1,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });

  const loginMutation = useMutation({
    mutationFn: api.auth.login,
    onSuccess: ({ user }) => queryClient.setQueryData(SESSION_KEY, user),
  });

  const changePasswordMutation = useMutation({
    mutationFn: api.auth.changePassword,
    onSuccess: ({ user }) => queryClient.setQueryData(SESSION_KEY, user),
  });

  const logoutMutation = useMutation({
    mutationFn: api.auth.logout,
    onSettled: () => {
      queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== SESSION_KEY[0] });
      queryClient.setQueryData(SESSION_KEY, null);
    },
  });

  const user = session.data ?? null;
  const isLoading = session.isPending || (session.isFetching && session.data === undefined);
  const isSessionError = session.isError;

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      // Keep the portal in a loading state while the first restore is in flight; do not
      // treat a network/proxy failure as "logged out" (that redirected users to /login).
      isLoading,
      isSessionError,
      retrySession: () => {
        void queryClient.refetchQueries({ queryKey: SESSION_KEY });
      },
      login: async (credentials) => (await loginMutation.mutateAsync(credentials)).user,
      logout: () => logoutMutation.mutateAsync(),
      changePassword: async (input) => (await changePasswordMutation.mutateAsync(input)).user,
      isLoggingOut: logoutMutation.isPending,
    }),
    [
      user,
      isLoading,
      isSessionError,
      queryClient,
      loginMutation,
      logoutMutation,
      changePasswordMutation,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used inside <AuthProvider>");
  }
  return context;
}
