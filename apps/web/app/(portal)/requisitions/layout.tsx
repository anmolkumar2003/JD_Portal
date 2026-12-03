import type { ReactNode } from "react";
import { notFound } from "next/navigation";

import { serverApi } from "@/lib/server-api";

export default async function RequisitionsLayout({ children }: { children: ReactNode }) {
  const { features } = await serverApi.config();
  if (!features.requisitions) notFound();
  return children;
}
