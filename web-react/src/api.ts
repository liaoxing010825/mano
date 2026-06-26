// Typed client for the mano-alto server API. Matches server.py / agent.py exactly.

export interface SessionSummary {
  session_id: string;
  title: string;
  created_at: string;
  updated_at: string;
  turn_count: number;
}

export interface ToolEvent {
  type: "tool_call" | "tool_result" | "compaction" | "approval_request";
  tool?: string;
  args?: string;
  result?: string;
  tokens?: number;
  turn?: number;
  // approval_request payload (populated when type === "approval_request"):
  command?: string;
  reason?: string;
  rule_name?: string;
  approval_id?: string;
  suggested_prefix?: { argv0?: string; path_prefix?: string };
  target_paths?: string[];
  tool_call_id?: string;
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
  | { type: "over_limit"; text: string; tokens?: number; stage?: "warn" | "blocked" }
  | { type: "final"; text: string; turns: number; tool_calls: number; peak_tokens: number; timings?: Timings | null }
  | { type: "error"; text: string };

// Events appended to a session's log, polled from GET /api/session/events.
// turn_start opens a turn; tool_progress is live shell stdout (UI only); turn_end
// settles it. approval_request fires when the shell tool hits an "ask" rule
// and is blocked waiting for the user's verdict — see ApprovalCard in
// ToolSteps.tsx. The rest match the persisted ToolEvent shapes.
export type LogEvent =
  | { type: "turn_start"; user: string; images?: string[]; seq?: number }
  | { type: "tool_call"; tool: string; args: string; turn: number; seq?: number }
  | { type: "tool_progress"; tool: string; chunk: string; turn: number; seq?: number }
  | { type: "tool_result"; tool: string; result: string; turn: number; image?: string; seq?: number }
  | { type: "compaction"; tokens: number; seq?: number }
  | { type: "over_limit"; text: string; tokens?: number; stage?: "warn" | "blocked"; seq?: number }
  | { type: "final"; text: string; turns: number; tool_calls: number; peak_tokens: number; timings?: Timings | null; seq?: number }
  | { type: "error"; text: string; seq?: number }
  | { type: "stopped"; text: string; seq?: number }
  | { type: "turn_end"; status: "ok" | "error" | "stopped" | "over_limit"; seq?: number }
  | {
      type: "approval_request";
      tool: string;
      tool_call_id?: string;
      turn: number;
      command: string;
      reason: string;
      rule_name?: string;
      target_paths?: string[];
      suggested_prefix?: { argv0?: string; path_prefix?: string };
      approval_id: string;
      seq?: number;
    };

export interface EventsPage {
  events: LogEvent[];
  offset: number;
  running: boolean;
}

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

// Reveal a path in the OS file manager (Finder/Explorer), highlighting the file —
// so the user can manually open & verify a path the agent cited. Returns {ok} or
// {error}; the server runs `open -R` (mac) / `explorer /select,` (Windows).
export async function revealFile(path: string): Promise<{ ok?: boolean; error?: string }> {
  const r = await fetch("/api/file/reveal", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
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
 * Start a chat turn in the BACKGROUND. Returns immediately; the turn runs
 * server-side and appends events to the session log, which the caller polls via
 * fetchEvents(). `started:false` (reason "busy") means a turn is already running.
 */
export async function startChat(
  sessionId: string | null,
  message: string,
  images?: string[],
): Promise<{ session_id: string; started: boolean; reason?: string }> {
  const r = await fetch("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId, message, images: images || [] }),
  });
  return r.json();
}

/** Poll a session's event log from `offset` bytes; returns new events + offset +
 *  whether the turn is still running. Reload = call with offset 0. */
export async function fetchEvents(sessionId: string, offset: number): Promise<EventsPage> {
  const r = await fetch(
    `/api/session/events?session=${encodeURIComponent(sessionId)}&offset=${offset}`,
  );
  return r.json();
}

/** Cancel a running background turn (kills any shell subprocess tree). */
export async function stopChat(sessionId: string): Promise<{ ok: boolean; stopping: boolean }> {
  const r = await fetch("/api/session/stop", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId }),
  });
  return r.json();
}

/** Resolve a pending shell-permission approval. The server unblocks the tool
 * waiter via permissions.respond(); for "allow_remember" it also persists a
 * rule to ~/.mano-alto/shell_permissions.json so the same prefix is silent
 * next time. */
export async function postShellApprove(
  sessionId: string,
  approvalId: string,
  decision: "allow_once" | "allow_remember" | "deny",
): Promise<{ ok: boolean; decision: string }> {
  const r = await fetch("/api/shell/approve", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: sessionId,
      approval_id: approvalId,
      decision,
    }),
  });
  return r.json();
}

// ---- onboarding / long-term memory (first-run) ----
export interface OnboardingAnswers {
  about_user?: string;
  preferences?: string;
  assistant_identity?: string;
  about_assistant?: string;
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
