"use client";

import { useQuery } from "@tanstack/react-query";
import { FileText } from "lucide-react";
import Link from "next/link";

import { EmptyState } from "@/components/empty-state";
import { ErrorState } from "@/components/error-state";
import { Breadcrumbs } from "@/components/layout/breadcrumbs";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { OfferStatus } from "@/types/api";

const STATUS_LABEL: Record<OfferStatus, string> = {
  draft: "Draft",
  pending_approval: "Pending approval",
  approved: "Approved",
  sent: "Sent",
  accepted: "Accepted",
  declined: "Declined",
  withdrawn: "Withdrawn",
};

export default function OffersPage() {
  const offers = useQuery({
    queryKey: ["offers", "list"],
    queryFn: () => api.offers.list(),
  });

  return (
    <div className="space-y-6">
      <Breadcrumbs items={[{ label: "Offers" }]} />
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Offers</h1>
        <p className="text-sm text-muted-foreground">
          Recent offers across jobs you can access. Open a candidate to create or advance an offer.
        </p>
      </div>

      {offers.isPending ? (
        <div className="space-y-3" aria-busy="true">
          <Skeleton className="h-24 w-full" />
          <Skeleton className="h-24 w-full" />
        </div>
      ) : offers.isError ? (
        <ErrorState
          error={offers.error}
          title="Could not load offers"
          onRetry={() => void offers.refetch()}
        />
      ) : (offers.data?.length ?? 0) === 0 ? (
        <EmptyState
          icon={FileText}
          title="No offers yet"
          description="Open a candidate profile and use the Offers tab to create one."
          action={
            <Link href="/candidates" className="text-sm text-primary hover:underline">
              Browse candidates
            </Link>
          }
        />
      ) : (
        <ul className="space-y-3">
          {offers.data!.map((offer) => (
            <li key={offer.id}>
              <Card>
                <CardHeader className="pb-2">
                  <CardTitle className="text-base">{offer.designation}</CardTitle>
                  <CardDescription>
                    {STATUS_LABEL[offer.status]}
                    {offer.job_title ? ` · ${offer.job_title}` : ""}
                    {offer.joining_date ? ` · Joins ${offer.joining_date}` : ""}
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  {offer.candidate_id ? (
                    <Link
                      href={`/candidates/${offer.candidate_id}?application=${offer.application_id}`}
                      className="text-sm text-primary hover:underline"
                    >
                      Open candidate
                    </Link>
                  ) : (
                    <span className="text-sm text-muted-foreground">No candidate link</span>
                  )}
                </CardContent>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
