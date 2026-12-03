"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarPlus, Loader2 } from "lucide-react";
import { useMemo, useState } from "react";
import { toast } from "sonner";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { ApiError, api } from "@/lib/api";
import { formatDateTime } from "@/lib/labels";
import { canManageJobs } from "@/lib/permissions";
import type { InterviewRoundMode, InterviewRoundType } from "@/types/api";

interface InterviewSchedulePanelProps {
  applicationId: string;
}

export function InterviewSchedulePanel({ applicationId }: InterviewSchedulePanelProps) {
  const { user } = useAuth();
  const canSchedule = canManageJobs(user?.role);
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [rescheduleId, setRescheduleId] = useState<string | null>(null);
  const [rescheduleWhen, setRescheduleWhen] = useState("");
  const [roundName, setRoundName] = useState("Technical round");
  const [type, setType] = useState<InterviewRoundType>("technical");
  const [mode, setMode] = useState<InterviewRoundMode>("video");
  const [scheduledAt, setScheduledAt] = useState("");
  const [duration, setDuration] = useState("60");
  const [meetingLink, setMeetingLink] = useState("");
  const [panelIds, setPanelIds] = useState<string[]>([]);

  const interviews = useQuery({
    queryKey: ["interviews", "application", applicationId],
    queryFn: () => api.interviews.list({ application_id: applicationId }),
  });

  const users = useQuery({
    queryKey: ["users", "lookup"],
    queryFn: () => api.users.lookup(),
    enabled: open,
  });

  const defaultSchedule = useMemo(() => {
    const d = new Date();
    d.setMinutes(0, 0, 0);
    d.setHours(d.getHours() + 24);
    return d.toISOString().slice(0, 16);
  }, []);

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: ["interviews"] });

  const create = useMutation({
    mutationFn: () =>
      api.interviews.create({
        application_id: applicationId,
        round_name: roundName.trim(),
        type,
        mode,
        scheduled_at: new Date(scheduledAt || defaultSchedule).toISOString(),
        duration_min: Number(duration) || 60,
        panel_user_ids: panelIds,
        meeting_link: meetingLink.trim() || null,
      }),
    onSuccess: () => {
      toast.success("Interview scheduled");
      setOpen(false);
      invalidate();
    },
    onError: (error) => {
      toast.error(error instanceof ApiError ? error.message : "Could not schedule interview");
    },
  });

  const cancel = useMutation({
    mutationFn: (id: string) => api.interviews.cancel(id),
    onSuccess: () => {
      toast.success("Interview cancelled");
      invalidate();
    },
    onError: (error) => {
      toast.error(error instanceof ApiError ? error.message : "Could not cancel");
    },
  });

  const reschedule = useMutation({
    mutationFn: () => {
      if (!rescheduleId || !rescheduleWhen) throw new Error("Missing time");
      return api.interviews.patch(rescheduleId, {
        scheduled_at: new Date(rescheduleWhen).toISOString(),
      });
    },
    onSuccess: () => {
      toast.success("Interview rescheduled");
      setRescheduleId(null);
      invalidate();
    },
    onError: (error) => {
      toast.error(error instanceof ApiError ? error.message : "Could not reschedule");
    },
  });

  const togglePanel = (id: string) => {
    setPanelIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  if (interviews.isPending) return <Skeleton className="h-32 w-full" />;
  if (interviews.isError) {
    return (
      <ErrorState
        error={interviews.error}
        title="Could not load interviews"
        onRetry={() => void interviews.refetch()}
      />
    );
  }

  const rows = interviews.data ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">Scheduled interviews</h2>
          <p className="text-sm text-muted-foreground">
            Panel invites and calendar notes are emailed when you schedule.
          </p>
        </div>
        {canSchedule && (
          <Button
            onClick={() => {
              setScheduledAt(defaultSchedule);
              setOpen(true);
            }}
          >
            <CalendarPlus className="h-4 w-4" aria-hidden />
            Schedule interview
          </Button>
        )}
      </div>

      {rows.length === 0 ? (
        <EmptyState
          icon={CalendarPlus}
          title="No rounds scheduled"
          description="Schedule a phone, technical, managerial, or HR interview for this application."
        />
      ) : (
        <ul className="space-y-3">
          {rows.map((row) => {
            const active = row.status === "scheduled" || row.status === "rescheduled";
            return (
              <li key={row.id}>
                <Card>
                  <CardHeader className="pb-2">
                    <CardTitle className="text-base">{row.round_name}</CardTitle>
                    <CardDescription>
                      {formatDateTime(row.scheduled_at)} · {row.type ?? "—"} · {row.mode ?? "—"} ·{" "}
                      {row.status}
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="space-y-2">
                    {(row.meeting_link || row.location) && (
                      <p className="text-sm text-muted-foreground">
                        {row.meeting_link || row.location}
                      </p>
                    )}
                    {canSchedule && active && (
                      <div className="flex flex-wrap gap-2">
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setRescheduleId(row.id);
                            const d = new Date(row.scheduled_at);
                            const pad = (n: number) => String(n).padStart(2, "0");
                            setRescheduleWhen(
                              `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`,
                            );
                          }}
                        >
                          Reschedule
                        </Button>
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={cancel.isPending}
                          onClick={() => {
                            if (window.confirm(`Cancel "${row.round_name}"?`)) {
                              cancel.mutate(row.id);
                            }
                          }}
                        >
                          Cancel
                        </Button>
                      </div>
                    )}
                  </CardContent>
                </Card>
              </li>
            );
          })}
        </ul>
      )}

      <Dialog open={Boolean(rescheduleId)} onOpenChange={(o) => !o && setRescheduleId(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Reschedule interview</DialogTitle>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor="iv-rs-when">New date and time</Label>
            <Input
              id="iv-rs-when"
              type="datetime-local"
              value={rescheduleWhen}
              onChange={(e) => setRescheduleWhen(e.target.value)}
            />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setRescheduleId(null)}>
              Close
            </Button>
            <Button
              disabled={!rescheduleWhen || reschedule.isPending}
              onClick={() => reschedule.mutate()}
            >
              Save
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[90vh] overflow-y-auto">
          <DialogHeader>
            <DialogTitle>Schedule interview</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="iv-round">Round name</Label>
              <Input
                id="iv-round"
                value={roundName}
                onChange={(e) => setRoundName(e.target.value)}
                maxLength={200}
              />
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="iv-type">Type</Label>
                <Select
                  id="iv-type"
                  value={type}
                  onChange={(e) => setType(e.target.value as InterviewRoundType)}
                >
                  <option value="phone">Phone</option>
                  <option value="technical">Technical</option>
                  <option value="managerial">Managerial</option>
                  <option value="hr">HR</option>
                </Select>
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="iv-mode">Mode</Label>
                <Select
                  id="iv-mode"
                  value={mode}
                  onChange={(e) => setMode(e.target.value as InterviewRoundMode)}
                >
                  <option value="video">Video</option>
                  <option value="onsite">Onsite</option>
                </Select>
              </div>
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <Label htmlFor="iv-when">When</Label>
                <Input
                  id="iv-when"
                  type="datetime-local"
                  value={scheduledAt}
                  onChange={(e) => setScheduledAt(e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="iv-dur">Duration (minutes)</Label>
                <Input
                  id="iv-dur"
                  type="number"
                  min={15}
                  max={480}
                  value={duration}
                  onChange={(e) => setDuration(e.target.value)}
                />
              </div>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="iv-link">Meeting link</Label>
              <Input
                id="iv-link"
                value={meetingLink}
                onChange={(e) => setMeetingLink(e.target.value)}
                placeholder="https://…"
              />
            </div>
            <div className="space-y-1.5">
              <Label>Panel</Label>
              <ul className="max-h-40 space-y-1 overflow-y-auto rounded-md border p-2 text-sm">
                {(users.data ?? []).map((u) => (
                  <li key={u.id}>
                    <label className="flex cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        checked={panelIds.includes(u.id)}
                        onChange={() => togglePanel(u.id)}
                      />
                      <span>
                        {u.full_name}{" "}
                        <span className="text-muted-foreground">({u.role})</span>
                      </span>
                    </label>
                  </li>
                ))}
                {users.isPending && <li className="text-muted-foreground">Loading users…</li>}
              </ul>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              Cancel
            </Button>
            <Button
              disabled={!roundName.trim() || create.isPending}
              onClick={() => create.mutate()}
            >
              {create.isPending ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : null}
              Schedule
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
