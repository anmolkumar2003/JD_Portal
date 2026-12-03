"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ClipboardList, Loader2, Plus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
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
import { useDepartments } from "@/hooks/use-lookups";
import { ApiError, api } from "@/lib/api";
import { canManageJobs, isAdmin } from "@/lib/permissions";
import type { RequisitionOut, RequisitionStatus } from "@/types/api";

const STATUS_LABEL: Record<RequisitionStatus, string> = {
  draft: "Draft",
  pending: "Pending",
  approved: "Approved",
  rejected: "Rejected",
};

export default function RequisitionsPage() {
  const { user } = useAuth();
  const router = useRouter();
  const queryClient = useQueryClient();
  const departments = useDepartments();
  const canRequest = canManageJobs(user?.role) || user?.role === "hiring_manager";
  const canDecide = isAdmin(user?.role) || user?.role === "hiring_manager";

  const [createOpen, setCreateOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [headcount, setHeadcount] = useState("1");
  const [departmentId, setDepartmentId] = useState("");
  const [justification, setJustification] = useState("");

  const list = useQuery({
    queryKey: ["requisitions", "list"],
    queryFn: api.requisitions.list,
  });

  const invalidate = () => void queryClient.invalidateQueries({ queryKey: ["requisitions"] });

  const create = useMutation({
    mutationFn: () =>
      api.requisitions.create({
        title: title.trim(),
        headcount: Number(headcount) || 1,
        department_id: departmentId || null,
        justification: justification.trim() || null,
      }),
    onSuccess: () => {
      toast.success("Requisition draft created");
      setCreateOpen(false);
      setTitle("");
      setJustification("");
      invalidate();
    },
    onError: (error) => {
      toast.error(error instanceof ApiError ? error.message : "Could not create requisition");
    },
  });

  const act = useMutation({
    mutationFn: async ({
      id,
      action,
    }: {
      id: string;
      action: "submit" | "approve" | "reject" | "convert";
    }) => {
      if (action === "submit") return api.requisitions.submit(id);
      if (action === "approve") return api.requisitions.approve(id);
      if (action === "reject") return api.requisitions.reject(id);
      return api.requisitions.convertToJob(id);
    },
    onSuccess: (result, vars) => {
      if (vars.action === "convert" && "job_id" in result) {
        toast.success("Job created from requisition");
        router.push(`/jobs/${result.job_id}`);
        return;
      }
      toast.success("Requisition updated");
      invalidate();
    },
    onError: (error) => {
      toast.error(error instanceof ApiError ? error.message : "Action failed");
    },
  });

  return (
    <div className="space-y-6">
      <Breadcrumbs items={[{ label: "Requisitions" }]} />
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Requisitions</h1>
          <p className="text-sm text-muted-foreground">
            Request headcount → submit → approve → convert into a draft job.
          </p>
        </div>
        {canRequest && (
          <Button onClick={() => setCreateOpen(true)}>
            <Plus className="h-4 w-4" aria-hidden />
            New requisition
          </Button>
        )}
      </div>

      {list.isPending ? (
        <div className="space-y-3" aria-busy="true">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : list.isError ? (
        <ErrorState
          error={list.error}
          title="Could not load requisitions"
          onRetry={() => void list.refetch()}
        />
      ) : (list.data?.length ?? 0) === 0 ? (
        <EmptyState
          icon={ClipboardList}
          title="No requisitions yet"
          description="Raise a requisition when a hiring manager needs a new opening."
        />
      ) : (
        <ul className="space-y-3">
          {list.data!.map((row) => (
            <RequisitionCard
              key={row.id}
              row={row}
              busy={act.isPending}
              canRequest={canRequest}
              canDecide={canDecide}
              onAction={(action) => act.mutate({ id: row.id, action })}
            />
          ))}
        </ul>
      )}

      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>New requisition</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="req-title">Title</Label>
              <Input
                id="req-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                maxLength={200}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="req-hc">Headcount</Label>
              <Input
                id="req-hc"
                type="number"
                min={1}
                max={100}
                value={headcount}
                onChange={(e) => setHeadcount(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="req-dept">Department</Label>
              <Select
                id="req-dept"
                value={departmentId}
                onChange={(e) => setDepartmentId(e.target.value)}
              >
                <option value="">None</option>
                {(departments.data ?? []).map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </Select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="req-why">Justification</Label>
              <Textarea
                id="req-why"
                value={justification}
                onChange={(e) => setJustification(e.target.value)}
                rows={3}
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              disabled={!title.trim() || create.isPending}
              onClick={() => create.mutate()}
            >
              {create.isPending ? <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> : null}
              Create draft
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}

function RequisitionCard({
  row,
  busy,
  canRequest,
  canDecide,
  onAction,
}: {
  row: RequisitionOut;
  busy: boolean;
  canRequest: boolean;
  canDecide: boolean;
  onAction: (action: "submit" | "approve" | "reject" | "convert") => void;
}) {
  return (
    <li>
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-base">{row.title}</CardTitle>
          <CardDescription>
            {STATUS_LABEL[row.status]} · Headcount {row.headcount}
            {row.justification ? ` · ${row.justification.slice(0, 80)}` : ""}
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-2">
          {canRequest && row.status === "draft" && (
            <Button size="sm" disabled={busy} onClick={() => onAction("submit")}>
              Submit
            </Button>
          )}
          {canDecide && row.status === "pending" && (
            <>
              <Button size="sm" disabled={busy} onClick={() => onAction("approve")}>
                Approve
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => onAction("reject")}
              >
                Reject
              </Button>
            </>
          )}
          {canRequest && row.status === "approved" && (
            <Button size="sm" disabled={busy} onClick={() => onAction("convert")}>
              Convert to job
            </Button>
          )}
          {row.status === "approved" && (
            <Button asChild size="sm" variant="outline">
              <Link href="/jobs">Jobs</Link>
            </Button>
          )}
        </CardContent>
      </Card>
    </li>
  );
}
