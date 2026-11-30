import { ScriptEditError, type Change, type Diff, type BumpPreview, type EditBody, type EditProblem, type Preview, type ScriptApi, type ScriptGroup, type ScriptLine, type VersionDetail, type VersionMeta, type VersionStats } from "./script";

// An in-memory stand-in for /api/script, with the same rules (patch/minor bumps, the 422 reasons, 409 on a stale base,
// locked lines needing confirm_locked) so the page can be built and shown before the server is wired in.
type V = VersionMeta & { groups: ScriptGroup[]; changes: Change[] };



const L = (id: string, normal: string[], extra: Partial<ScriptLine> & { moods?: Record<string, string[]> } = {}): ScriptLine => {
  const { moods, ...rest } = extra;
  return { id, locked: false, placeholders: [], variants: { normal, ...(moods ?? {}) }, ...rest };
};

const SEED: ScriptGroup[] = [
  { stage: "identity", lines: [
    L("identity.ask", ["Namaste, kya main {name} ji se baat kar rahi hoon?"], { placeholders: ["name"], describe: "First words: confirms who is on the line", moods: { continue: ["Ji, main {name} ji se hi baat kar rahi hoon na?"] } }),
    L("identity.wrong_person", ["Maaf kijiye, galat number lag gaya. Aapka din shubh ho."], { locked: true, describe: "Spoken when the wrong person picks up" }),
  ] },
  { stage: "opening", lines: [
    L("opening.intro", ["Main Pari, SolarSquare se bol rahi hoon. Aapne solar ke baare mein poochha tha."], { describe: "Introduces the caller and why they called", moods: { brisk: ["Main Pari, SolarSquare se. Aapne solar ke liye poochha tha."] } }),
    L("opening.consent", ["Kya aapke paas do minute hain?", "Kya abhi do minute baat kar sakte hain?"], { moods: { empathetic: ["Agar abhi samay na ho toh bata dijiye, main baad mein call kar lungi."] } }),
  ] },
  { stage: "bill", lines: [
    L("bill.ask", ["Aapka mahine ka bijli bill lagbhag kitna aata hai?"], { moods: { brisk: ["Mahine ka bijli bill kitna aata hai?"], continue: ["Toh mahine ka bill lagbhag kitna hota hai?"] } }),
    L("bill.ack", ["Achha, {amount} rupaye ka bill hai. Theek hai."], { placeholders: ["amount"] }),
  ] },
  { stage: "meter", lines: [L("meter.ask", ["Kya aapke ghar mein government meter laga hai?"], { moods: { continue: ["Aur meter government wala hi hai na?"] } })] },
  { stage: "roof", lines: [L("roof.ask", ["Aapki chhat lagbhag kitne square feet ki hogi?"], { moods: { empathetic: ["Andaaza bhi chalega, bilkul sahi naap zaroori nahi hai."] } })] },
  { stage: "slot", lines: [L("slot.offer", ["Kal ke liye teen slot hain: subah, dopahar ya shaam. Kaunsa theek rahega?"], { moods: { continue: ["Toh subah, dopahar ya shaam, kaunsa slot theek rahega?"] } })] },
  { stage: "close", lines: [
    L("close.confirm", ["Bahut achha {name} ji, kal {slot} ko hamare expert aayenge. Visit bilkul free hai."], { placeholders: ["name", "slot"], describe: "Confirms the visit" }),
    L("close.thanks", ["Dhanyavaad, aapka din shubh ho."], { locked: true }),
  ] },
  { stage: "callback", lines: [L("callback.ack", ["Koi baat nahi, main {when} ko dobara call karungi."], { placeholders: ["when"] })] },
  { stage: "acks", lines: [L("ack.generic", ["Ji, samajh gayi.", "Achha, theek hai.", "Ji haan."])] },
];

const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x));
const NOW = Date.parse("2026-11-27T09:30:00Z");

function seedVersions(): V[] {
  const v100: V = { version: "1.0.0", parent: null, hash: "9f2c1a7e", note: "Imported from the packaged script", author: "import", created_at: new Date(NOW - 6 * 86400e3).toISOString(), is_live: false, bump_reason: "major: imported from the packaged script", status: "deprecated", groups: clone(SEED), changes: [] };
  const g101 = clone(SEED); g101[1].lines[0].variants.normal[0] = "Main Pari, SolarSquare se bol rahi hoon. Aapne solar ke baare mein jaankari maangi thi.";
  const v101: V = { version: "1.0.1", parent: "1.0.0", hash: "41be09d3", note: "Softer intro", author: "ashwin", created_at: new Date(NOW - 3 * 86400e3).toISOString(), is_live: true, bump_reason: "patch: wording (opening.intro)", status: "stable", groups: g101, changes: [{ line_id: "opening.intro", mood: "normal", op: "set", index: 0, text: g101[1].lines[0].variants.normal[0], original_text: "Main Pari from SolarSquare. You had asked about solar." }] };
  const g110 = clone(g101); g110[2].lines[0].variants.brisk.push("Bijli bill mahine ka kitna?");
  const v110: V = { version: "1.1.0", parent: "1.0.1", hash: "c07d5b12", note: "A second brisk bill question", author: "ashwin", created_at: new Date(NOW - 20 * 3600e3).toISOString(), is_live: false, bump_reason: "minor: new variant (bill.ask brisk)", status: "candidate", groups: g110, changes: [{ line_id: "bill.ask", mood: "brisk", op: "add", text: "Bijli bill mahine ka kitna?" }] };
  return [v100, v101, v110];
}

const meta = (v: V): VersionMeta => ({ version: v.version, parent: v.parent, hash: v.hash, note: v.note, author: v.author, created_at: v.created_at, is_live: v.is_live, bump_reason: v.bump_reason, status: v.status });
const words = (t: string) => t.trim().split(/\s+/).filter(Boolean).length;
const phs = (t: string) => new Set([...t.matchAll(/\{(\w+)\}/g)].map((m) => m[1]));
const bump = (v: string, minor: boolean) => { const [a, b, c] = v.split(".").map(Number); return minor ? `${a}.${b + 1}.0` : `${a}.${b}.${c + 1}`; };
const lines = (v: V) => v.groups.flatMap((g) => g.lines);
const flat = (v: V) => new Map(lines(v).map((l) => [l.id, Object.entries(l.variants).flatMap(([m, ts]) => ts.map((t) => `${m}: ${t}`))]));

function diff(a: V, b: V): Diff {
  const fa = flat(a), fb = flat(b);
  const out: Diff = { a: a.version, b: b.version, added: [], removed: [], changed: [] };
  for (const [id, vs] of fb) if (!fa.has(id)) out.added.push({ id, variants: vs });
  for (const id of fa.keys()) if (!fb.has(id)) out.removed.push({ id });
  for (const [id, vs] of fb) {
    const old = fa.get(id);
    if (!old) continue;
    const removed = old.filter((x) => !vs.includes(x)), added = vs.filter((x) => !old.includes(x));
    if (removed.length || added.length) out.changed.push({ id, removed, added });
  }
  return out;
}


// "Written in any language, converted to how Pari speaks": the fake only handles a visible marker.
function convert(text: string): { text: string; original?: string } {
  if (/[a-z]/i.test(text) && /\b(you|your|the|please|hello|bill|is|are)\b/i.test(text) && !/\b(aap|hai|hoon|kya|nahi)\b/i.test(text)) {
    return { text: `${text.trim().replace(/\.$/, "")}, aap dekh lijiye.`, original: text };
  }
  return { text };
}

export function createScriptMock(opts: { readOnly?: boolean; delayMs?: number } = {}): ScriptApi {
  const versions = seedVersions();
  const wait = <T,>(x: T) => new Promise<T>((r) => setTimeout(() => r(clone(x)), opts.delayMs ?? 0));
  const find = (v: string) => { const x = versions.find((q) => q.version === v); if (!x) throw new ScriptEditError("Unknown version", 404, "not_found"); return x; };
  const latest = () => versions[versions.length - 1];
  const live = () => versions.find((v) => v.is_live)!;

  const validate = (base: V, changes: Change[], confirm: boolean): EditProblem[] => {
    const probs: EditProblem[] = [];
    for (const c of changes) {
      const line = lines(base).find((l) => l.id === c.line_id);
      const index = c.index ?? -1;
      const reasons: string[] = [];
      if (!line) reasons.push("unknown line");
      else {
        const op = c.op ?? "set";
        const cur = line.variants[c.mood] ?? [];
        if (op !== "set" && op !== "add" && op !== "remove") reasons.push("unknown op");
        if (op === "remove") {
          if (index < 0 || index >= cur.length) reasons.push("no such variant");
          if (cur.length <= 1) reasons.push("at least one variant per mood");
        } else {
          const t = (c.text ?? "").trim();
          if (op === "add" && cur.length >= 3) reasons.push("a mood holds at most 3 variants");
          if (op === "set" && (index < 0 || index >= cur.length)) reasons.push("no such variant");
          if (!t) reasons.push("the text is empty");
          else {
            const conv = convert(t).text;
            const missing = line.placeholders.filter((p) => !phs(conv).has(p));
            if (missing.length) reasons.push(`placeholders missing: ${missing.map((p) => `{${p}}`).join(" ")}`);
            if (/\b(100%|guarantee|guaranteed|free solar|zero bill)\b/i.test(conv)) reasons.push("claim check: promises a result the company cannot guarantee");
            if (words(conv) > 20) reasons.push(`too long: ${words(conv)} words (at most 20)`);
            if (/\b(karta hoon|karunga|raha hoon|bolta hoon)\b/i.test(conv)) reasons.push("Pari speaks in the feminine (karti hoon, karungi, rahi hoon)");
            if (op === "set" && cur[index] === t) reasons.push("the text is unchanged");
          }
        }
        if (line.locked && !confirm) reasons.push("this line is locked and spoken exactly as written; confirm_locked is needed");
      }
      if (reasons.length) probs.push({ line_id: c.line_id, mood: c.mood, index, reasons });
    }
    return probs;
  };

  // What an edit would create: wording is a patch; a new variant, a removed one or a confirmed locked line is a minor bump.
  const planBump = (b: EditBody): BumpPreview => {
    const base = latest();
    const lockedIds = new Set(lines(base).filter((l) => l.locked).map((l) => l.id));
    const hit = (f: (c: Change) => boolean) => b.changes.find(f);
    const locked = hit((c) => lockedIds.has(c.line_id));
    const shape = hit((c) => (c.op ?? "set") !== "set");
    const minor = locked ?? shape;
    const reason = locked ? `meaning of a locked line changed (${locked.line_id})` : shape ? `${shape.op === "remove" ? "variant removed" : "new variant"} (${shape.line_id} ${shape.mood})` : `wording (${b.changes[0]?.line_id})`;
    return { base_version: base.version, next_version: bump(base.version, !!minor), bump: minor ? "minor" : "patch", reason };
  };
  const check = (b: EditBody) => {
    if (opts.readOnly) throw new ScriptEditError("The script is read-only: the server has no database", 403, "read_only");
    const base = latest();
    if (b.base_version !== base.version) throw new ScriptEditError("A newer version exists", 409, "conflict", [], base.version);
    const problems = validate(base, b.changes, b.confirm_locked);
    if (problems.length) throw new ScriptEditError("Some changes are not valid", 422, "invalid", problems);
  };

  const api: ScriptApi = {
    isMock: true,
    bump: async (b) => { await wait(0); check(b); return wait(planBump(b)); },
    versions: () => wait({ editable: !opts.readOnly, live: live().version, latest: latest().version, versions: [...versions].reverse().map(meta) }),
    version: async (v) => { const x = find(v); return wait<VersionDetail>({ ...meta(x), editable: !opts.readOnly, changes: x.changes, groups: x.groups }); },
    diff: async (a, b) => wait(diff(find(a), find(b))),
    edit: async (b: EditBody) => {
      await wait(0);
      check(b);
      const plan = planBump(b);
      const base = latest();
      const groups = clone(base.groups);
      const done: Change[] = [];
      for (const c of b.changes) {
        const line = groups.flatMap((g) => g.lines).find((l) => l.id === c.line_id)!;
        const arr = (line.variants[c.mood] ??= []);
        const op = c.op ?? "set";
        if (op === "remove") { arr.splice(c.index!, 1); done.push({ ...c, op }); continue; }
        const conv = convert(c.text!.trim());
        if (op === "add") { arr.push(conv.text); } else arr[c.index!] = conv.text;
        done.push({ ...c, op, text: conv.text, ...(conv.original ? { original_text: conv.original } : {}) });
      }
      const nv: V = { version: plan.next_version, status: "experimental", bump_reason: `${plan.bump}: ${plan.reason}`, parent: base.version, hash: Math.random().toString(16).slice(2, 10), note: b.note, author: b.author || "ashwin", created_at: new Date().toISOString(), is_live: false, groups, changes: done };
      versions.push(nv);
      return meta(nv);
    },
    makeLive: async (v) => {
      await wait(0);
      if (opts.readOnly) throw new ScriptEditError("The script is read-only", 403, "read_only");
      const x = find(v);
      versions.forEach((q) => { q.is_live = q === x; });
      return meta(x);
    },
    markStable: async (v, note) => {
      await wait(0);
      if (opts.readOnly) throw new ScriptEditError("The script is read-only", 403, "read_only");
      if (!note.trim()) throw new ScriptEditError("A note is required", 422, "note_required");
      const x = find(v); if (x.status !== "candidate") throw new ScriptEditError("Only a candidate can be marked stable", 422, "invalid"); x.status = "stable";
      return meta(x);
    },
    stats: async (): Promise<VersionStats[]> => wait([
      { version: "1.0.0", calls: 142, outcomes: { meeting: 31, callback: 22, not_interested: 61, other: 28 }, repeats: 17, faq_misses: 9, avg_call_s: 118, avg_questions: 5.1, annoyed_or_repeat: 12 },
      { version: "1.0.1", calls: 96, outcomes: { meeting: 27, callback: 15, not_interested: 38, other: 16 }, repeats: 9, faq_misses: 6, avg_call_s: 126, avg_questions: 5.4, annoyed_or_repeat: 6 },
    ]),
    preview: (text: string): Preview => {
      // No endpoint in the fake: use the browser's own voice when there is one, else pretend for a moment.
      const synth = typeof speechSynthesis !== "undefined" ? speechSynthesis : null;
      if (synth && typeof SpeechSynthesisUtterance !== "undefined") {
        const u = new SpeechSynthesisUtterance(text);
        u.lang = "hi-IN";
        const ended = new Promise<void>((res) => { u.onend = () => res(); u.onerror = () => res(); });
        synth.cancel();
        synth.speak(u);
        return { stop: () => synth.cancel(), ended };
      }
      let t: ReturnType<typeof setTimeout>;
      const ended = new Promise<void>((res) => { t = setTimeout(res, 1500); });
      return { stop: () => clearTimeout(t), ended };
    },
  };
  return api;
}
