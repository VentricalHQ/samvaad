import { describe, expect, it } from "vitest";
import { backoffMs, planAutoConnect, shouldAutoReconnect } from "./autoConnect";

const have = { inputs: ["mic1", "default"], outputs: ["spk1", "default"] };

describe("planAutoConnect", () => {
  it("connects silently when granted and both devices were saved", () => {
    expect(planAutoConnect("granted", { inputId: "mic1", outputId: "spk1" }, have)).toEqual({ action: "connect", inputId: "mic1", outputId: "spk1" });
  });
  it("treats the saved browser default (empty id) as present", () => {
    expect(planAutoConnect("granted", { inputId: "", outputId: "" }, have)).toEqual({ action: "connect", inputId: "", outputId: "" });
  });
  it("waits for a click when nothing was ever saved", () => {
    expect(planAutoConnect("granted", { inputId: null, outputId: null }, have)).toEqual({ action: "wait" });
    expect(planAutoConnect("granted", { inputId: "mic1", outputId: null }, have)).toEqual({ action: "wait" });
  });
  it("never connects on its own when permission is prompt or unsupported", () => {
    expect(planAutoConnect("prompt", { inputId: "mic1", outputId: "spk1" }, have)).toEqual({ action: "wait" });
    expect(planAutoConnect("unsupported", { inputId: "mic1", outputId: "spk1" }, have)).toEqual({ action: "wait" });
  });
  it("reports denied so the operator is told how to re-enable it", () => {
    expect(planAutoConnect("denied", { inputId: "mic1", outputId: "spk1" }, have)).toEqual({ action: "denied" });
  });
  it("does not connect when a saved device is gone", () => {
    expect(planAutoConnect("granted", { inputId: "gone", outputId: "spk1" }, have)).toEqual({ action: "device-missing" });
    expect(planAutoConnect("granted", { inputId: "mic1", outputId: "gone" }, have)).toEqual({ action: "device-missing" });
  });
});

describe("backoffMs", () => {
  it("doubles from 1 s and caps at 10 s", () => {
    expect([0, 1, 2, 3, 4, 5, 20].map(backoffMs)).toEqual([1000, 2000, 4000, 8000, 10000, 10000, 10000]);
  });
});

describe("shouldAutoReconnect", () => {
  const base = { wantConnected: true, perm: "granted" as const, callLive: false, state: "error" };
  it("reconnects after a drop when granted and idle", () => expect(shouldAutoReconnect(base)).toBe(true));
  it("not after the operator pressed Disconnect", () => expect(shouldAutoReconnect({ ...base, wantConnected: false })).toBe(false));
  it("not while a call is running", () => expect(shouldAutoReconnect({ ...base, callLive: true })).toBe(false));
  it("not without a granted permission (that would prompt)", () => expect(shouldAutoReconnect({ ...base, perm: "prompt" })).toBe(false));
  it("only from the error state", () => {
    expect(shouldAutoReconnect({ ...base, state: "connected" })).toBe(false);
    expect(shouldAutoReconnect({ ...base, state: "connecting" })).toBe(false);
  });
});
