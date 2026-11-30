import { beforeEach, describe, expect, it, vi } from "vitest";
import { callStart, getSnap, steps, timings } from "./callStart";

beforeEach(() => { callStart.clear(); vi.spyOn(console, "info").mockImplementation(() => {}); });

describe("steps", () => {
  it("the voice step finishes when the server answers or the call has started", () => {
    expect(steps({ click: 0 }, true)[0].done).toBe(false);
    expect(steps({ click: 0, posted: 5 }, true)[0].done).toBe(true);
    expect(steps({ click: 0, started: 5 }, true)[0].done).toBe(true);
  });
  it("audio follows the connection, dialling ends with the first bot turn or audio", () => {
    expect(steps({}, false)[1].done).toBe(false);
    expect(steps({ firstTurn: 9 }, true)[2].done).toBe(true);
    expect(steps({ firstAudio: 9 }, true)[2].done).toBe(true);
    expect(steps({ posted: 1 }, true)[2].done).toBe(false);
  });
});

describe("timings", () => {
  it("is the time in each stage, plus the total", () => {
    expect(timings({ click: 100, posted: 1300, started: 1350, firstTurn: 2000, firstAudio: 2100 })).toEqual({
      "POST /api/calls answered": 1200, "call.started event": 50, "first bot turn": 650, "first audio chunk": 100, "total to first words": 2000,
    });
  });
  it("skips a stage that was not seen", () => expect(timings({ click: 0, posted: 400 })).toEqual({ "POST /api/calls answered": 400 }));
});

describe("callStart", () => {
  it("records each moment once and ends on the first words", () => {
    callStart.begin("Asha", () => {}, 0);
    callStart.mark("posted", 500); callStart.mark("posted", 900);
    expect(getSnap().marks.posted).toBe(500);
    expect(getSnap().active).toBe(true);
    callStart.mark("firstTurn", 1500);
    expect(getSnap().active).toBe(false);
    expect(console.info).toHaveBeenCalledTimes(1);
  });
  it("ignores moments when no start is in progress", () => {
    callStart.mark("started", 5);
    expect(getSnap().marks).toEqual({});
  });
  it("a failure shows the error, a cancel clears it and is remembered", () => {
    callStart.begin("Asha", () => {}, 0);
    callStart.fail("No stable script yet");
    expect(getSnap()).toMatchObject({ active: false, error: "No stable script yet" });
    callStart.begin("Asha", () => {}, 0);
    callStart.cancel();
    expect(getSnap().active).toBe(false);
    expect(callStart.wasCancelled()).toBe(true);
    callStart.fail("late error");
    expect(getSnap().error).toBeNull();
  });
});
