import { Mic, MicOff, TriangleAlert } from "lucide-react";
import { Button, Drawer } from "@/design-system";
import { DENIED_HELP } from "@/audio/autoConnect";
import { useAudio, type Device } from "@/audio/AudioProvider";
import { cn } from "@/lib/cn";

const selectClass =
  "h-9 w-full rounded-input border border-border bg-surface px-3 text-sm text-text transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring/60 disabled:opacity-50";

function DeviceSelect({
  label, value, devices, onChange, disabled, defaultLabel,
}: {
  label: string; value: string; devices: Device[]; onChange: (id: string) => void; disabled?: boolean; defaultLabel: string;
}) {
  // A saved device that is no longer plugged in falls back to the default entry.
  const known = value === "" || devices.some((d) => d.id === value);
  return (
    <label className="block min-w-0 space-y-1.5">
      <span className="block text-xs font-medium text-muted">{label}</span>
      <select className={selectClass} value={known ? value : ""} disabled={disabled} onChange={(e) => onChange(e.target.value)}>
        <option value="">{defaultLabel}</option>
        {devices.map((d) => (
          <option key={d.id} value={d.id}>{d.label}</option>
        ))}
      </select>
    </label>
  );
}

// Browser audio setup, opened from the call bar's audio chip. The operator's Chrome is the only
// audio endpoint (the server may be a pod with no sound devices).
export function AudioSetup({ open, onClose }: { open: boolean; onClose: () => void }) {
  const a = useAudio();
  const connected = a.state === "connected";
  const busy = a.state === "connecting";
  const locked = connected || busy;
  const pct = Math.min(100, Math.round(a.level * 400));

  return (
    <Drawer open={open} title="Audio setup" description="Pick the devices the call uses, then connect" onClose={onClose}>
      <div className="space-y-4">
        {!a.secure && (
          <p role="alert" className="flex items-start gap-2 rounded-input bg-danger-bg p-2.5 text-xs text-danger-fg">
            <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            Browser audio needs a secure page. Open this console at http://localhost:&lt;port&gt; or over https, not a network IP.
          </p>
        )}
        {a.perm === "denied" && (
          <p role="alert" className="flex items-start gap-2 rounded-input bg-danger-bg p-2.5 text-xs text-danger-fg">
            <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            {DENIED_HELP}
          </p>
        )}
        {a.notice && (
          <p role="status" className="flex items-start gap-2 rounded-input bg-warning-bg p-2.5 text-xs text-warning-fg">
            <TriangleAlert className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            {a.notice}. Pick the devices below, then connect.
          </p>
        )}
        <DeviceSelect label="Input (mic)" value={a.inputId} devices={a.inputs} onChange={a.setInputId}
          disabled={locked || !a.secure} defaultLabel="Browser default" />
        <DeviceSelect label="Output (speaker)" value={a.outputId} devices={a.outputs} onChange={a.setOutputId}
          disabled={locked || !a.canPickOutput} defaultLabel={a.canPickOutput ? "Browser default" : "Browser default (not selectable here)"} />
        <label className="block space-y-1.5">
          <span className="block text-xs font-medium text-muted">Input mode</span>
          <select className={selectClass} value={a.inputMode} disabled={locked || !a.secure}
            onChange={(e) => a.setInputMode(e.target.value as "phone" | "laptop")}>
            <option value="phone">Phone line (BlackHole): raw audio</option>
            <option value="laptop">Laptop mic: noise suppression and echo cancellation</option>
          </select>
        </label>

        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-muted">Input level</span>
            <span className={cn(connected ? "text-success-fg" : "text-subtle")}>
              {connected ? "Connected" : busy ? "Connecting…" : "Not connected"}
            </span>
          </div>
          <div className="h-2 overflow-hidden rounded-pill bg-surface-2" role="meter" aria-label="Input level" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
            <div className="h-full bg-accent transition-[width] duration-100" style={{ width: `${pct}%` }} />
          </div>
        </div>

        {connected ? (
          <Button variant="secondary" onClick={a.disconnect}>
            <MicOff className="h-4 w-4" />
            Disconnect
          </Button>
        ) : (
          <Button loading={busy} disabled={!a.secure || a.perm === "denied"} onClick={() => void a.connect()}>
            <Mic className="h-4 w-4" />
            Connect
          </Button>
        )}
        {a.error && a.error !== DENIED_HELP && <p role="alert" className="text-xs text-danger-fg">{a.error}</p>}
        <p className="text-xs text-subtle">
          Phone line (bridge): Input BlackHole 2ch · Output BlackHole 16ch. Local test: laptop mic and headphones.
        </p>
      </div>
    </Drawer>
  );
}
