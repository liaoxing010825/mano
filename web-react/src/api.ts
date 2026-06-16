// Typed client for the mano-alto server API. Matches server.py / agent.py exactly.

export interface SessionSummary {
  session_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  turn_count: number;
}

export interface ToolEvent {
  type: "tool_call" | "tool_result" | "compaction";
  tool?: string;
  args?: string;
  result?: string;
  tokens?: number;
  turn?: number;
}

export interface Timings {
  prefill_tps?: number;
  decode_tps?: number;
  ttft_ms?: number;
  cached_tokens?: number;
}

export interface TurnStats {
  turns?: number;
  tool_calls?: number;
  peak_tokens?: number;
  timings?: Timings | null;
}

export interface Turn {
  user: string;
  events: ToolEvent[];
  final: string;
  stats: TurnStats;
}

export interface SessionRecord {
  session_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  peak_tokens: number;
  messages: unknown[];
  turns: Turn[];
}

export interface SkillSummary {
  name: string;
  description: string;
  source: "builtin" | "user";
  tag: string;
  enabled: boolean;
}

// SSE event union streamed from POST /api/chat.
export type ChatEvent =
  | { type: "session"; session_id: string }
  | { type: "tool_call"; tool: string; args: string; turn: number }
  | { type: "tool_result"; tool: string; result: string; turn: number }
  | { type: "compaction"; tokens: number }
  | { type: "final"; text: string; turns: number; tool_calls: number; peak_tokens: number; timings?: Timings | null }
  | { type: "error"; text: string };

export async function listSessions(): Promise<SessionSummary[]> {
  const r = await fetch("/api/sessions");
  return r.json();
}

export async function getSession(id: string): Promise<SessionRecord | null> {
  const r = await fetch("/api/session?id=" + encodeURIComponent(id));
  if (!r.ok) return null;
  return r.json();
}

export async function deleteSession(id: string): Promise<boolean> {
  const r = await fetch("/api/session/delete", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: id }),
  });
  const res = await r.json();
  return !!res.ok;
}

export async function listSkills(): Promise<SkillSummary[]> {
  const r = await fetch("/api/skills");
  return r.json();
}

export async function uploadSkill(
  filename: string,
  kind: "md" | "zip",
  contentB64: string,
  tag?: string,
): Promise<{ ok: boolean; name?: string; error?: string }> {
  const r = await fetch("/api/skills/upload", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename, kind, content_b64: contentB64, tag: tag || "" }),
  });
  return r.json();
}

export async function deleteSkill(name: string): Promise<{ ok: boolean; message?: string }> {
  const r = await fetch("/api/skills/delete", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  return r.json();
}

export async function toggleSkill(
  name: string,
  enabled: boolean,
): Promise<{ ok: boolean; message?: string }> {
  const r = await fetch("/api/skills/toggle", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, enabled }),
  });
  return r.json();
}

export async function transcribe(blob: Blob): Promise<{ ok: boolean; text?: string; error?: string }> {
  const r = await fetch("/api/voice/transcribe?ext=webm", {
    method: "POST",
    headers: { "Content-Type": "application/octet-stream" },
    body: blob,
  });
  return r.json();
}

// Read a data-workspace file behind a reference citation (jailed to data/).
export interface FileContent {
  path: string;
  content: string;
  truncated: boolean;
  bytes: number;
}
export async function fetchFile(path: string): Promise<FileContent | { error: string }> {
  const r = await fetch("/api/file?path=" + encodeURIComponent(path));
  return r.json();
}

/**
 * Fire-and-forget: tell the server to spawn the ASR daemon now, so its ~20s cold
 * load runs in parallel with the user granting mic access and speaking. Called on
 * mic-button press. Errors are swallowed — transcribe() will still ensure the
 * daemon is up as a fallback.
 */
export function prewarmVoice(): void {
  fetch("/api/voice/prewarm", { method: "POST" }).catch(() => {});
}

/**
 * Stream a chat turn. Calls onEvent for each parsed SSE event.
 * Returns when the stream ends ([DONE]). Pass an AbortSignal to stop.
 */
export async function streamChat(
  sessionId: string | null,
  message: string,
  onEvent: (ev: ChatEvent) => void,
  signal?: AbortSignal,
  images?: string[],
): Promise<void> {
  const resp = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, message, images: images || [] }),
    signal,
  });
  const reader = resp.body!.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  let done = false;
  while (!done) {
    const { done: rd, value } = await reader.read();
    if (rd) break;
    buf += decoder.decode(value, { stream: true });
    const parts = buf.split("\n\n");
    buf = parts.pop() || "";
    for (const part of parts) {
      const line = part.replace(/^data: /, "");
      if (line === "[DONE]") {
        done = true;
        break;
      }
      try {
        onEvent(JSON.parse(line) as ChatEvent);
      } catch {
        /* ignore malformed */
      }
    }
  }
}

// ---- onboarding / long-term memory (first-run) ----
export interface OnboardingAnswers {
  about_user?: string;
  about_assistant?: string;
  preferences?: string;
}

export async function getOnboarding(): Promise<{ bootstrapped: boolean }> {
  const r = await fetch("/api/onboarding");
  return r.json();
}

// Current long-term profile answers (parsed back from ~/.mano-alto/memory/user.md),
// for the editable profile page. Empty object if none saved yet.
export async function getProfile(): Promise<{ answers: OnboardingAnswers }> {
  const r = await fetch("/api/profile");
  return r.json();
}

export async function submitOnboarding(
  answers: OnboardingAnswers | null,
): Promise<{ ok: boolean; bootstrapped: boolean }> {
  const r = await fetch("/api/onboarding", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(answers ? { answers } : { skip: true }),
  });
  return r.json();
}
