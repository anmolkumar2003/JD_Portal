"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, Loader2, Plus } from "lucide-react";
import { useState } from "react";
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
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { ApiError, api } from "@/lib/api";
import { canManageJobs, isAdmin } from "@/lib/permissions";
import type { OfferOut, OfferStatus } from "@/types/api";

const STATUS_LABEL: Record<OfferStatus, string> = {
  draft: "Draft",
  pending_approval: "Pending approval",
  approved: "Approved",
  sent: "Sent",
  accepted: "Accepted",
  declined: "Declined",
  withdrawn: "Withdrawn",
};

interface OfferPanelProps {
  applicationId: string;
  defaultDesignation?: string;
}

export function OfferPanel({ applicationId, defaultDesignation = "" }: OfferPanelProps) {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const canEdit = canManageJobs(user?.role);
  const canApprove = isAdmin(user?.role) || user?.role === "hiring_manager";
  const [createOpen, setCreateOpen] = useState(false);
  const [designation, setDesignation] = useState(defaultDesignation);
  const [joiningDate, setJoiningDate] = useState("");
  const [baseCtc, setBaseCtc] = useState("");

  const offers = useQuery({
    queryKey: ["offers", "application", applicationId],
    queryFn: () => api.offers.list({ application_id: applicationId }),
  });

  const invalidate = () => {
    void queryClient.invalidateQueries({ queryKey: ["offers"] });
    void queryClient.invalidateQueries({ queryKey: ["applications", "detail", applicationId] });
    void queryClient.invalidateQueries({ queryKey: ["jobs"] });
  };

  const create = useMutation({
    mutationFn: () =>
      api.offers.create({
        application_id: applicationId,
        designation: designation.trim(),
        joining_date: joiningDate || null,
        ctc_breakdown: baseCtc.trim() ? { base: Number(baseCtc) } : {},
        approval_chain: [],
      }),
    onSuccess: () => {
      toast.success("Offer draft created");
      setCreateOpen(false);
      invalidate();
    },
    onError: (error) => {
      toast.error(error instanceof ApiError ? error.message : "Could not create offer");
    },
  });

  const act = useMutation({
    mutationFn: async ({
      id,
      action,
    }: {
      id: string;
      action: "submit" | "approve" | "send" | "accept";
    }) => {
      if (action === "submit") return api.offers.submit(id);
      if (action === "approve") return api.offers.approve(id);
      if (action === "send") return api.offers.send(id);
      return api.offers.accept(id);
    },
    onSuccess: (row, vars) => {
      const labels = {
        submit: "Submitted for approval",
        approve: "Offer approved",
        send: "Offer letter generated",
        accept: "Marked accepted — openings updated",
      } as const;
      toast.success(labels[vars.action]);
      if (vars.action === "accept" && row.job_openings != null) {
        toast.message(`Job openings left: ${row.job_openings}`);
      }
      invalidate();
    },
    onError: (error) => {
      toast.error(error instanceof ApiError ? error.message : "Action failed");
    },
  });

  if (offers.isPending) {
    return <Skeleton className="h-40 w-full" />;
  }

  if (offers.isError) {
    return (
      <ErrorState
        error={offers.error}
        title="Could not load offers"
        onRetry={() => void offers.refetch()}
      />
    );
  }

  const rows = offers.data ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">Offers</h2>
          <p className="text-sm text-muted-foreground">
            Draft → approve → send letter → accept (closes one opening).
          </p>
        </div>
        {canEdit && (
          <Button
            onClick={() => {
              setDesignation(defaultDesignation);
              setCreateOpen(true);
            }}
          >
            <Plus className="h-4 w-4" aria-hidden />
            New offer
          </Button>
        )}
      </div>

      {rows.length === 0 ? (
        <EmptyState
          icon={FileText}
          title="No offers yet"
          description="Create an offer when you are ready to hire this candidate for this role."
        />
      ) : (
        <ul className="space-y-3">
          {rows.map((offer) => (
            <OfferCard
              key={offer.id}
              offer={offer}
              busy={act.isPending}
              canEdit={canEdit}
              canApprove={canApprove}
              onAction={(action) => act.mutate({ id: offer.id, action })}
            />
          ))}
        </ul>
      )}

      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create offer</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="offer-designation">Designation</Label>
              <Input
                id="offer-designation"
                value={designation}
                onChange={(e) => setDesignation(e.target.value)}
                maxLength={200}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="offer-joining">Joining date</Label>
              <Input
                id="offer-joining"
                type="date"
                value={joiningDate}
                onChange={(e) => setJoiningDate(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="offer-ctc">Base CTC (optional)</Label>
              <Input
                id="offer-ctc"
                type="number"
                inputMode="numeric"
                value={baseCtc}
                onChange={(e) => setBaseCtc(e.target.value)}
                placeholder="e.g. 1800000"
              />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button
              disabled={!designation.trim() || create.isPending}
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

function OfferCard({
  offer,
  busy,
  canEdit,
  canApprove,
  onAction,
}: {
  offer: OfferOut;
  busy: boolean;
  canEdit: boolean;
  canApprove: boolean;
  onAction: (action: "submit" | "approve" | "send" | "accept") => void;
}) {
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">{offer.designation}</CardTitle>
        <CardDescription>
          {STATUS_LABEL[offer.status]}
          {offer.joining_date ? ` · Joins ${offer.joining_date}` : ""}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-wrap gap-2">
        {canEdit && offer.status === "draft" && (
          <Button size="sm" disabled={busy} onClick={() => onAction("submit")}>
            Submit for approval
          </Button>
        )}
        {canApprove && offer.status === "pending_approval" && (
          <Button size="sm" disabled={busy} onClick={() => onAction("approve")}>
            Approve
          </Button>
        )}
        {canEdit && offer.status === "approved" && (
          <Button size="sm" disabled={busy} onClick={() => onAction("send")}>
            Send letter
          </Button>
        )}
        {canEdit && offer.status === "sent" && (
          <Button size="sm" disabled={busy} onClick={() => onAction("accept")}>
            Mark accepted
          </Button>
        )}
      </CardContent>
    </Card>
  );
}
