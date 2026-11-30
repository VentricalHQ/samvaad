import type { EntryPatch, NewEntry, ObjEntry, ObjectionsApi } from "@/lib/objections";
import type { Plan } from "./meaning";

export const CANNOT_RETYPE = "This server cannot change the type yet. Save it as the reviewer suggested, or add the text under the right type from its tab.";
export const CANNOT_RECLASSIFY = "This server cannot change a lesson into a look-alike (or back) yet. Save it as the reviewer suggested.";

type Api = Pick<ObjectionsApi, "create" | "update">;

export type SaveHooks = {
  answerAlreadySaved?: boolean; // a retry after the answer was saved: do not create it twice
  onAnswer?: (e: ObjEntry) => void; // the proposed answer exists now
  onEntry?: (e: ObjEntry) => void; // the entry changed type or kind
  merged?: (e: ObjEntry) => void; // the new meaning already existed: the suggestion was closed as a duplicate, which is a success
  decided?: (e: ObjEntry) => void; // the lesson was approved or rejected
};

// Carry out a plan for one suggestion, in an order that cannot leave a half-applied lesson.
//   1. The optional proposed answer is created first: its claims check can refuse (422), and then nothing else has
//      changed. It is created as "suggested" (waiting for approval in Review).
//   2. A type or kind change goes next, on its own, and is checked, because a server that does not support it
//      answers with the entry unchanged.
//   3. Only then is the lesson approved.
// A rejection is a single call.
export async function saveLesson(api: Api, entry: Pick<ObjEntry, "id" | "type" | "kind">, plan: Plan, hooks: SaveHooks = {}): Promise<void> {
  if (plan.action === "reject") {
    const rejected = await api.update(entry.id, { status: "rejected" }); // await first: `hook?.(await x)` skips x with no hook
    hooks.decided?.(rejected);
    return;
  }

  if (plan.answer && !hooks.answerAlreadySaved) {
    const body: NewEntry = { type: plan.answer.type, kind: "rebuttal", text: plan.answer.text, status: "suggested" };
    let made = await api.create(body);
    // A server that ignores `status` would have approved it (and the bot could speak it): pull it back at once.
    if (made.status !== "suggested") made = await api.update(made.id, { status: "suggested" });
    hooks.onAnswer?.(made);
  }

  if (plan.type || plan.kind) {
    const patch: EntryPatch = { ...(plan.type ? { type: plan.type } : {}), ...(plan.kind ? { kind: plan.kind } : {}) };
    const moved = await api.update(entry.id, patch);
    if (moved.merged_into) { hooks.merged?.(moved); hooks.decided?.({ ...moved, status: "rejected" }); return; } // nothing left to approve
    if (plan.type && moved.type !== plan.type) throw new Error(CANNOT_RETYPE);
    if (plan.kind && moved.kind !== plan.kind) throw new Error(CANNOT_RECLASSIFY);
    hooks.onEntry?.(moved);
  }

  const approved = await api.update(entry.id, { status: "approved" });
  hooks.decided?.(approved);
}

// ---- the Reviewed list ------------------------------------------------------------------------

export const UNDO_WINDOW_MS = 24 * 60 * 60 * 1000;

// A decision can be undone for 24 hours after it was made.
export function canUndo(reviewedAt: string, nowMs: number): boolean {
  const t = Date.parse(reviewedAt);
  return Number.isFinite(t) && nowMs - t >= 0 && nowMs - t <= UNDO_WINDOW_MS;
}

// Where the server has no "reviewed" list yet: rejected entries, plus approved ones that came from the AI or a call.
export function reviewedFromLists(rejected: readonly ObjEntry[], approved: readonly ObjEntry[]) {
  const learned = approved.filter((e) => e.source === "real_call" || e.source === "ai" || e.created_by === "ai");
  return [
    ...rejected.map((e) => ({ ...e, decision: "rejected" as const, reviewed_by: null, reviewed_at: e.updated_at })),
    ...learned.map((e) => ({ ...e, decision: "approved" as const, reviewed_by: null, reviewed_at: e.updated_at })),
  ].sort((a, b) => b.reviewed_at.localeCompare(a.reviewed_at));
}
