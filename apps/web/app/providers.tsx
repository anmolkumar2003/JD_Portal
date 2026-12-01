"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "next-themes";
import { useEffect, useState, type ReactNode } from "react";
import { Toaster } from "sonner";

import { AuthProvider } from "@/hooks/use-auth";

function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        retry: 1,
        refetchOnWindowFocus: false,
      },
    },
  });
}

export function Providers({ children }: { children: ReactNode }) {
  const [queryClient] = useState(makeQueryClient);
  useEffect(() => {
    // End-to-end tests wait for this before typing, so input is not lost to hydration.
    document.documentElement.dataset.hydrated = "true";
  }, []);
  useEffect(() => {
    // Dev-only long-task reporting (hang diagnosis guardrail).
    if (process.env.NODE_ENV !== "development") return;
    if (typeof PerformanceObserver === "undefined") return;
    let observer: PerformanceObserver | null = null;
    try {
      observer = new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) {
          if (entry.duration >= 50) {
            // eslint-disable-next-line no-console -- intentional local perf signal
            console.warn(
              `[perf] long task ${Math.round(entry.duration)}ms at ${Math.round(entry.startTime)}ms`,
            );
          }
        }
      });
      observer.observe({ type: "longtask", buffered: true });
    } catch {
      // Safari / unsupported: ignore
    }
    return () => observer?.disconnect();
  }, []);
  return (
    <ThemeProvider attribute="class" defaultTheme="light" enableSystem disableTransitionOnChange>
      <QueryClientProvider client={queryClient}>
        <AuthProvider>{children}</AuthProvider>
        <Toaster
          position="bottom-right"
          richColors
          closeButton
          toastOptions={{
            className: "glass-strong !border-border/50",
          }}
        />
      </QueryClientProvider>
    </ThemeProvider>
  );
}
