import { useCallback, useEffect, useState } from "react";
import type { Library, ObjEntry, ObjectionsApi } from "@/lib/objections";
import { setTypeLabels } from "./model";

export type LibraryState =
  | { status: "loading" }
  | { status: "error"; error: Error }
  | { status: "ready"; lib: Library };

// Loads the whole library once and keeps it in step with what the server returns for each change,
// so counts, badges and sections update without another fetch.
export function useLibrary(api: ObjectionsApi) {
  const [state, setState] = useState<LibraryState>({ status: "loading" });

  const reload = useCallback(() => {
    setState({ status: "loading" });
    api.list().then((lib) => { setTypeLabels(lib.labels); setState({ status: "ready", lib }); }, (e: Error) => setState({ status: "error", error: e }));
  }, [api]);

  useEffect(reload, [reload]);

  // Reload without flashing the skeleton (new suggestions arrived from a call).
  const refresh = useCallback(() => {
    api.list().then((lib) => setState({ status: "ready", lib }), () => { /* keep what is on screen */ });
  }, [api]);

  const edit = useCallback((fn: (items: ObjEntry[]) => ObjEntry[]) => {
    setState((s) => (s.status === "ready" ? { status: "ready", lib: { ...s.lib, items: fn(s.lib.items) } } : s));
  }, []);

  return {
    state,
    reload,
    refresh,
    upsert: (e: ObjEntry) => edit((items) => (items.some((i) => i.id === e.id) ? items.map((i) => (i.id === e.id ? e : i)) : [...items, e])),
    addMany: (es: ObjEntry[]) => edit((items) => [...items, ...es]),
    drop: (id: string) => edit((items) => items.filter((i) => i.id !== id)),
  };
}
