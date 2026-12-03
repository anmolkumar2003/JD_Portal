"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarDays } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { Breadcrumbs } from "@/components/layout/breadcrumbs";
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
import { Textarea } from "@/components/ui/textarea";
import { useAuth } from "@/hooks/use-auth";
import { ApiError, api } from "@/lib/api";
import { formatDateTime, RECOMMENDATION_LABELS } from "@/lib/labels";
import { canManageJobs } from "@/lib/permissions";
import type { InterviewOut, InterviewRecommendation } from "@/types/api";

const RECS: InterviewRecommendation[] = ["strong_no", "no", "mixed", "yes", "strong_yes"];

function toLocalInput(iso: string): string {
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export default function InterviewsPage() {
  const { user } = useAuth();
  const canEdit = canManageJobs(user?.role);
  const queryClient = useQueryClient();
  const [scoreFor, setScoreFor] = useState<InterviewOut | null>(null);
  const [rescheduleFor, setRescheduleFor] = useState<InterviewOut | null>(null);
  const [when, setWhen] = useState("");
  const [recommendation, setRecommendation] = useState<InterviewRecommendation>("mixed");
  const [comments, setComments] = useState("");
  const [overall, setOverall] = useState("3");

  const interviews = useQuery({
    queryKey: ["interviews", "list"],
    queryFn: () => api.interviews.list(),
  });

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: ["interviews"] });

  const submit = useMutation({
    mutationFn: () => {
      if (!scoreFor) throw new Error("No interview selected");
      return api.interviews.submitScorecard(scoreFor.id, {
        ratings: { overall: Number(overall) },
        comments: comments.trim() || null,
        recommendation,
      });
    },
    onSuccess: () => {
      toast.success("Scorecard submitted");
      setScoreFor(null);
      setComments("");
      invalidate();
    },
    onError: (error) => {
      toast.error(error instanceof ApiError ? error.message : "Could not submit scorecard");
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
      if (!rescheduleFor || !when) throw new Error("Missing time");
      return api.interviews.patch(rescheduleFor.id, {
        scheduled_at: new Date(when).toISOString(),
      });
    },
    onSuccess: () => {
      toast.success("Interview rescheduled");
      setRescheduleFor(null);
      invalidate();
    },
    onError: (error) => {
      toast.error(error instanceof ApiError ? error.message : "Could not reschedule");
    },
  });

  return (
    <div className="space-y-6">
      <Breadcrumbs items={[{ label: "Interviews" }]} />
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Interviews</h1>
        <p className="text-sm text-muted-foreground">
          Scheduled rounds on jobs you can access. Submit a scorecard when you are on the panel.
          Schedule new rounds from a candidate profile.
        </p>
      </div>

      {interviews.isPending ? (
        <div className="space-y-3" aria-busy="true">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : interviews.isError ? (
        <ErrorState
          error={interviews.error}
          title="Could not load interviews"
          onRetry={() => void interviews.refetch()}
        />
      ) : (interviews.data?.length ?? 0) === 0 ? (
        <EmptyState
          icon={CalendarDays}
          title="No interviews yet"
          description="Open a candidate and use Schedule interview on the Interviews tab."
          action={
            <Link href="/candidates" className="text-sm text-primary hover:underline">
              Browse candidates
            </Link>
          }
        />
      ) : (
        <ul className="space-y-3">
          {interviews.data!.map((row) => {
            const active = row.status === "scheduled" || row.status === "rescheduled";
            return (
              <li key={row.id}>
                <Card>
                  <CardHeader className="pb-2">
                    <CardTitle className="text-base">{row.round_name}</CardTitle>
                    <CardDescription>
                      {row.candidate ?? "Candidate"}
                      {row.job_title ? ` · ${row.job_title}` : ""}
                      {` · ${formatDateTime(row.scheduled_at)}`}
                      {` · ${row.status}`}
                    </CardDescription>
                  </CardHeader>
                  <CardContent className="flex flex-wrap gap-2">
                    {row.candidate_id && (
                      <Button asChild size="sm" variant="outline">
                        <Link
                          href={`/candidates/${row.candidate_id}?application=${row.application_id}`}
                        >
                          Open candidate
                        </Link>
                      </Button>
                    )}
                    {active && (
                      <Button size="sm" onClick={() => setScoreFor(row)}>
                        Submit scorecard
                      </Button>
                    )}
                    {canEdit && active && (
                      <>
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={() => {
                            setRescheduleFor(row);
                            setWhen(toLocalInput(row.scheduled_at));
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
                      </>
                    )}
                  </CardContent>
                </Card>
              </li>
            );
          })}
        </ul>
      )}

      <Dialog open={Boolean(scoreFor)} onOpenChange={(open) => !open && setScoreFor(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Scorecard — {scoreFor?.round_name}</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="sc-overall">Overall (1–5)</Label>
              <Select id="sc-overall" value={overall} onChange={(e) => setOverall(e.target.value)}>
                {[1, 2, 3, 4, 5].map((n) => (
                  <option key={n} value={String(n)}>
                    {n}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="sc-rec">Recommendation</Label>
              <Select
                id="sc-rec"
                value={recommendation}
                onChange={(e) => setRecommendation(e.target.value as InterviewRecommendation)}
              >
                {RECS.map((r) => (
                  <option key={r} value={r}>
                    {RECOMMENDATION_LABELS[r]}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="sc-comments">Comments</Label>
              <Textarea
                id="sc-comments"
                value={comments}
                onChange={(e) => setComments(e.target.value)}
                rows={4}
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setScoreFor(null)}>
              Cancel
            </Button>
            <Button disabled={submit.isPending} onClick={() => submit.mutate()}>
              Submit
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog
        open={Boolean(rescheduleFor)}
        onOpenChange={(open) => !open && setRescheduleFor(null)}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Reschedule — {rescheduleFor?.round_name}</DialogTitle>
          </DialogHeader>
          <div className="space-y-1.5">
            <Label htmlFor="rs-when">New date and time</Label>
            <Input
              id="rs-when"
              type="datetime-local"
              value={when}
              onChange={(e) => setWhen(e.target.value)}
            />
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setRescheduleFor(null)}>
              Close
            </Button>
            <Button disabled={!when || reschedule.isPending} onClick={() => reschedule.mutate()}>
              Save
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
