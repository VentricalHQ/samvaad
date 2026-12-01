// Shapes mirror src/voice_agent/events.py (event payloads) and CallRecord.to_dict() (saved calls).
export type Speaker = "bot" | "customer";
export type ConvMode = "script" | "natural" | "agent"; // "agent": instruction-led, no script
export type StageStatus = "pending" | "passed" | "failed" | "skipped";

// The reply chooser's judgement after a customer turn: its top candidates against the line the controller picked.
export type Chooser = {
  controller_pick: string | null;
  candidates?: string[]; // the lines it chose between
  ranked: { id: string; score: number }[]; // top three
  agree: boolean | null;
  guess?: boolean; // too little support behind the label: the chooser is guessing
  label?: string | null;
  chooser_version?: string | null;
  applied?: boolean; // Samvaad's pick was the one said
  blocked_by?: string | null; // why not: samvad_below_threshold, same_as_script, not_an_alternative_here, gates_not_passed, no_alternative
};

import type { CallListener } from "./listener";
import type { WriterInfo, WriterUsed } from "./writer";

export type Turn = {
  index: number;
  speaker: Speaker;
  text: string;
  at: number;
  sentiment: string | null;
  interrupted: boolean;
  latency_ms: number | null;
  line_id: string | null;
  generated?: boolean; // Natural mode: the AI wrote this bot line
  fallback?: boolean; // Natural mode: fell back to the scripted line
  intent?: string | null; // customer turns: what the controller took this for (answer, objection, question, ...)
  detected?: string | null; // ... the objection type or question id behind it
  source?: string | null; // ... "parser" or "llm"
  decided_by?: string | null; // bot turns: who chose the line, "samvad" or "script"
  timings?: { first_sentence_reused?: boolean; tts_ms?: number | null; total_ms?: number | null } | null; // bot turns: what the speed switches change
  listener?: string | null; // customer turns: who turned the speech into text, "sarvam" or "suno"
  stt_ms?: number | null; // ... speech end to final transcript
  writer?: WriterInfo | null; // bot turns the reply writer was asked about: who wrote it (null: a scripted line)
  chooser?: Chooser | null; // customer turns: what the reply chooser would say next, against what the controller picked
  shadow?: { label?: string | null; confidence?: number | null; ms?: number | null; model_version?: string | null } | null; // the shadow model's reading
};

export type Outcome = {
  outcome: string | null;
  sub_outcome: string | null;
  lead_score: number | null;
  summary: string | null;
  cost_inr: number;
  generated_turns?: number;
  fallback_turns?: number;
  callback_label?: string | null;
  callback_at?: string | null;
};

export type ServerEvent =
  | { type: "call.started"; data: { call_id: string; lead_name: string; mode?: ConvMode } }
  | { type: "stage"; data: { stage: string; status: StageStatus } }
  | { type: "partial"; data: { text: string } }
  | { type: "turn"; data: Turn }
  | { type: "fields"; data: { fields: Record<string, unknown>; flags: string[] } }
  | { type: "sentiment"; data: { sentiment: string } }
  | { type: "latency"; data: { turn_index: number; ms: number } }
  | { type: "outcome"; data: Outcome }
  | { type: "handover"; data: Record<string, never> }
  | { type: "call.ended"; data: { call_id: string } }
  | { type: "error"; data: { message: string } }
  | { type: "learning"; data: { call_id: string; lead_name?: string; suggestions: number | unknown[] } }
  | { type: "human_call"; data: { id: string; status: "queued" | "transcribing" | "analysing" | "done" | "failed"; suggestions?: number } };

export type CallSummary = {
  id: string;
  name: string;
  started_at: number;
  outcome: string | null;
  sub_outcome: string | null;
  score: number | null;
  mode?: ConvMode;
  callback_label?: string | null;
  callback_at?: string | null;
  ended_at?: number | null; // newer servers: lets the list show a duration
  suggestions?: number; // newer servers: library entries learned from this call
  human?: boolean; // an uploaded human call, not one the bot made
  humanOutcome?: string | null; // human calls: meeting_booked, callback, not_interested, ...
  duration_s?: number | null; // human calls: length of the recording
  status?: string; // human calls: queued, transcribing, analysing, done or failed
  writer_version?: string | null; // the Likho version picked for this call; absent on the default server
  models?: { writer_version?: string | null } | null;
};

export type SavedCall = {
  call_id: string;
  lead_name: string;
  started_at: number;
  ended_at: number | null;
  fields: Record<string, unknown>;
  flags: string[];
  outcome: string | null;
  sub_outcome: string | null;
  lead_score: number | null;
  summary: string | null;
  cost_inr: number;
  mode?: ConvMode;
  generated_turns?: number;
  fallback_turns?: number;
  callback_label?: string | null;
  callback_at?: string | null;
  samvad?: { choices: number; applied: number; share: number | null } | null; // replies where there was a real choice, how many Samvaad decided
  writer_used?: WriterUsed | null; // replies the writer was asked about, by who said them
  writer_turns?: number | null;
  writer_cost_inr?: number | null;
  listener?: CallListener | null; // who was asked to listen, and who did
  models?: { bundle?: string | null; intent?: string | null; chooser?: string | null; writer?: string | null; writer_version?: string | null; writer_url?: string | null; suno?: string | null } | null; // what the call ran with; writer: set only when Samvaad's own model wrote replies
  agent_name?: string | null; // who spoke on the call (the persona's name)
  script?: { version: string; family?: string | null; hash?: string | null; questions_hash?: string | null; objections_hash?: string | null } | null; // the script this call ran on
  turns: Omit<Turn, "index">[];
};

export type Health = {
  mode: "bridge" | "local" | "browser";
  input_device: string | null;
  output_device: string | null;
  voice: string;
  agent_name: string;
  conversation_mode?: ConvMode;
  stages?: string[]; // the controller's stage order
  optional_stages?: string[]; // stages captured only if volunteered, never asked on their own
  sarvam_key: boolean;
  replay: string | null;
  audio_connected: boolean | null; // null = no audio hub (replay mode)
};
