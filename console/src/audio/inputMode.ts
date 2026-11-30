// "Phone line (BlackHole)": the bot hears the Ozonetel call through a virtual device, so browser
// DSP would only mangle it. "Laptop mic": a real room mic, where echo cancellation and noise
// suppression help.
export type InputMode = "phone" | "laptop";

export function defaultInputMode(deviceLabel: string | undefined): InputMode {
  return deviceLabel && /blackhole/i.test(deviceLabel) ? "phone" : "laptop";
}

export function audioConstraintsFor(mode: InputMode) {
  const on = mode === "laptop";
  return { echoCancellation: on, noiseSuppression: on, autoGainControl: false };
}
