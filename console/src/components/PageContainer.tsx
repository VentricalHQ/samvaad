import type { ReactNode } from "react";
import { cn } from "@/lib/cn";

export function PageContainer({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn("mx-auto max-w-[1600px] px-4 py-4 md:px-6 md:py-6", className)}>{children}</div>;
}
