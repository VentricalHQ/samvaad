export type LiveEvent = { event: "speech_start" | "speech_end" | "partial" | "final" | "error" | "done"; text?: string; confidence?: { mean: number; min: number } | null; message?: string };
export type LiveListen = { send: (pcm: ArrayBuffer) => void; end: () => void; close: () => void };

// A streaming listener: send 16 kHz PCM16 chunks, get the words back as they are heard. Nothing is stored on the server.
export function openLive(engine: string, onEvent: (e: LiveEvent) => void): Promise<LiveListen> {
  return new Promise((resolve, reject) => {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/api/labs/listen/live?engine=${encodeURIComponent(engine)}`);
    ws.binaryType = "arraybuffer";
    let opened = false, finished = false;
    const finish = () => { if (!finished) { finished = true; onEvent({ event: "done" }); } };
    ws.onopen = () => {
      opened = true;
      resolve({ send: (b) => { if (ws.readyState === WebSocket.OPEN) ws.send(b); }, end: () => { if (ws.readyState === WebSocket.OPEN) ws.send("end"); }, close: () => ws.close() });
    };
    ws.onerror = () => { if (!opened) reject(new Error("Could not open the live connection")); };
    ws.onmessage = (m) => { try { const e = JSON.parse(String(m.data)) as LiveEvent; if (e.event === "done") finish(); else onEvent(e); } catch { /* ignore a malformed message */ } };
    ws.onclose = () => { if (opened) finish(); };
  });
}
