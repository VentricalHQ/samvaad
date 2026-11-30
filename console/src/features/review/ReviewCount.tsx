import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useCall } from "@/features/call/CallProvider";
import { getObjectionsApi } from "@/lib/objectionsApi";
import { inboxItems } from "../objections/model";

type Ctx = { count: number; setCount: (n: number) => void; refresh: () => void };
const ReviewCountContext = createContext<Ctx>({ count: 0, setCount: () => {}, refresh: () => {} });

// How many suggestions are waiting for review: the badge on the Review tab. Loaded once, reloaded when a call has
// been analysed, and set directly by the Review page after each decision so the badge never lags behind.
export function ReviewCountProvider({ children }: { children: ReactNode }) {
  const { lastLearning } = useCall();
  const [count, setCount] = useState(0);
  const api = useMemo(() => getObjectionsApi(), []);
  const refresh = useCallback(() => {
    api.list().then((lib) => setCount(inboxItems(lib.items).length), () => { /* keep the last number */ });
  }, [api]);
  useEffect(refresh, [refresh, lastLearning?.key]);
  return <ReviewCountContext.Provider value={{ count, setCount, refresh }}>{children}</ReviewCountContext.Provider>;
}

export const useReviewCount = () => useContext(ReviewCountContext);
