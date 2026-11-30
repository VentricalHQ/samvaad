import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

// cn merges conditional class names and de-duplicates conflicting Tailwind utilities
// (the standard shadcn helper). Used by every design-system primitive.
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
