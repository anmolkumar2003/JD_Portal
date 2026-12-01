"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { ApiError, api } from "@/lib/api";

const NOTIFICATIONS_KEY = ["notifications"] as const;

function notificationsPollMs(failureCount: number, error: Error | null): number | false {
  // Stop hammering the Next.js → API proxy when the API is down (hang diagnosis).
  if (error instanceof ApiError && (error.code === "network_error" || error.code === "timeout")) {
    return false;
  }
  if (failureCount <= 0) return 30_000;
  if (failureCount === 1) return 60_000;
  return false;
}

export function useNotifications() {
  return useQuery({
    queryKey: NOTIFICATIONS_KEY,
    queryFn: ({ signal }) => api.notifications.list({ signal }),
    refetchInterval: (query) =>
      notificationsPollMs(query.state.fetchFailureCount, query.state.error),
    retry: 1,
  });
}

export function useMarkNotificationRead() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.notifications.markRead(id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: NOTIFICATIONS_KEY });
    },
  });
}

export function useMarkAllNotificationsRead() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => api.notifications.markAllRead(),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: NOTIFICATIONS_KEY });
    },
  });
}
