// Decisions about connecting audio without a click. Pure, so the rules are testable; the provider
// supplies the browser facts (permission state, saved choices, which devices exist).
//
// Rule of thumb: getUserMedia is only called without a user gesture when the browser has ALREADY
// granted the microphone. In "prompt" or "denied" we wait for the operator to press Connect.

export type PermState = "granted" | "prompt" | "denied" | "unsupported";

export type AutoPlan =
  | { action: "connect"; inputId: string; outputId: string }
  | { action: "wait" } // permission not granted yet, or nothing saved: the operator presses Connect
  | { action: "denied" } // blocked in the browser: show how to re-enable
  | { action: "device-missing" }; // a saved device is gone: fall back to default and ask the operator to check

export function planAutoConnect(
  perm: PermState,
  saved: { inputId: string | null; outputId: string | null }, // null = never saved; "" = browser default
  available: { inputs: readonly string[]; outputs: readonly string[] },
): AutoPlan {
  if (perm === "denied") return { action: "denied" };
  if (perm !== "granted") return { action: "wait" };
  if (saved.inputId === null || saved.outputId === null) return { action: "wait" };
  const inputGone = saved.inputId !== "" && !available.inputs.includes(saved.inputId);
  const outputGone = saved.outputId !== "" && !available.outputs.includes(saved.outputId);
  if (inputGone || outputGone) return { action: "device-missing" };
  return { action: "connect", inputId: saved.inputId, outputId: saved.outputId };
}

// Reconnect delays: 1 s, 2 s, 4 s, 8 s, then 10 s at most.
export const MAX_BACKOFF_MS = 10_000;
export function backoffMs(attempt: number): number {
  return Math.min(MAX_BACKOFF_MS, 1000 * 2 ** Math.max(0, attempt));
}

// Reconnect on its own only when it was connected on purpose (not disconnected by the operator),
// the browser has granted the mic, and no call is running (a live call's audio drop ends that call).
export function shouldAutoReconnect(s: { wantConnected: boolean; perm: PermState; callLive: boolean; state: string }): boolean {
  return s.wantConnected && s.perm === "granted" && !s.callLive && s.state === "error";
}

export const DENIED_HELP =
  "Microphone is blocked for this page. In Chrome, click the icon to the left of the address bar, open Microphone, choose Allow, then reload.";
export const DEVICE_MISSING_NOTICE = "Saved device not found, check audio";
