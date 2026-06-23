import { Fragment, useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import Sidebar from "../components/Sidebar";
import Composer from "../components/Composer";
import ToolSteps from "../components/ToolSteps";
import References from "../components/References";
import ConfirmDialog, { useConfirm } from "../components/ConfirmDialog";
import { extractReferences } from "../references";
import { IconGrid, IconExternalLink } from "../icons";
import {
  listSessions,
  getSession,
  deleteSession,
  startChat,
  fetchEvents,
  stopChat,
  revealFile,
  type SessionSummary,
  type ToolEvent,
  type TurnStats,
  type LogEvent,
} from "../api";

// A rendered turn in the chat view.
interface ChatTurn {
  user: string;
  images?: string[]; // attached image srcs (data URLs locally, /api/file paths when reloaded)
  events: ToolEvent[];
  final: string;
  stats: TurnStats | null;
  streaming: boolean;
  error?: boolean;
  liveOutput?: string; // transient: live shell stdout for the in-flight tool (not persisted)
}

const POLL_MS = 1000;

// ---- path linkify: make file paths in answers revealable in Finder ----
// Match paths the agent cites so the user can jump to them. Conservative so we
// don't grab ordinary "a/b" tokens or URLs:
//   - absolute: macOS/Linux well-known roots, or a Windows drive path
//   - relative: only paths under a known workspace top dir (output/, wind/, ...);
//     the reveal endpoint resolves these under the workspace.
// Trailing punctuation (中文/英文) is excluded from the match.
const _STOP = "[^\\s)）\"'，,；;：:、`]+";
const PATH_RE = new RegExp(
  `(?:\\/(?:Users|home|Applications|tmp|var|opt|etc|private|Volumes)\\/${_STOP}` +
    `|[A-Za-z]:\\\\${_STOP}` +
    `|(?<![\\/\\w.])(?:output|processed|wind|uploads|memory|contracts|legal|data)\\/${_STOP})`,
  "g",
);

function RevealIcon({ path }: { path: string }) {
  return (
    <button
      onClick={() => revealFile(path)}
      title={`在 Finder 中定位：${path}`}
      className="inline-flex align-middle mx-1.5 -translate-y-px text-term-faint hover:text-term-accent transition-colors"
    >
      <IconExternalLink className="w-3.5 h-3.5 inline" />
    </button>
  );
}

// Turn a plain string into [text, <RevealIcon/> after each path, text...].
// Strings with no path pass through unchanged.
function linkifyPaths(text: string, keyPrefix: string): React.ReactNode {
  if (!text.includes("/") && !text.includes("\\")) return text;
  const out: React.ReactNode[] = [];
  let last = 0;
  let m: RegExpExecArray | null;
  PATH_RE.lastIndex = 0;
  let i = 0;
  while ((m = PATH_RE.exec(text)) !== null) {
    const path = m[0];
    if (m.index > last) out.push(text.slice(last, m.index));
    out.push(path);
    out.push(<RevealIcon key={`${keyPrefix}-${i++}`} path={path} />);
    last = m.index + path.length;
  }
  if (out.length === 0) return text;
  if (last < text.length) out.push(text.slice(last));
  return out;
}

// Recursively apply linkifyPaths to string children, leaving rich nodes (links,
// bold, inline code, ...) untouched. Used by the markdown leaf components below.
function linkifyChildren(children: React.ReactNode, keyPrefix: string): React.ReactNode {
  if (typeof children === "string") return linkifyPaths(children, keyPrefix);
  if (Array.isArray(children)) {
    return children.map((c, i) =>
      typeof c === "string" ? (
        <Fragment key={i}>{linkifyPaths(c, `${keyPrefix}-${i}`)}</Fragment>
      ) : (
        c
      ),
    );
  }
  return children;
}

// ReactMarkdown component overrides: linkify paths inside text-bearing leaves
// (paragraphs, list items, table cells, AND inline code — the model often wraps a
// path in backticks). Fenced code BLOCKS are left verbatim.
const MD_COMPONENTS = {
  p: ({ children }: { children?: React.ReactNode }) => <p>{linkifyChildren(children, "p")}</p>,
  li: ({ children }: { children?: React.ReactNode }) => <li>{linkifyChildren(children, "li")}</li>,
  td: ({ children }: { children?: React.ReactNode }) => <td>{linkifyChildren(children, "td")}</td>,
  code: ({ className, children }: { className?: string; children?: React.ReactNode }) => {
    // react-markdown v9 dropped the `inline` prop. A fenced block carries a
    // `language-*` className and/or multiline text; inline `code` has neither —
    // those (e.g. `/Users/.../note.md`) get the reveal icon, blocks stay verbatim.
    const text = typeof children === "string" ? children : "";
    const isBlock = !!className || text.includes("\n");
    return <code className={className}>{isBlock ? children : linkifyChildren(children, "code")}</code>;
  },
};


export default function ChatPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [busy, setBusy] = useState(false);
  const chatRef = useRef<HTMLDivElement>(null);
  const { confirm, dialog } = useConfirm();
  // Polling state: which session we're polling, byte offset consumed, and guards
  // so polls never overlap and a stale session's poll can't clobber the view.
  const pollSidRef = useRef<string | null>(null);
  const offsetRef = useRef(0);
  const pollingRef = useRef(false);
  const pollTimerRef = useRef<number | null>(null);

  function refreshSessions() {
    listSessions().then(setSessions).catch(() => {});
  }
  useEffect(() => {
    refreshSessions();
    const sid = searchParams.get("sid");
    if (sid) openSession(sid);
    return () => stopPolling();   // stop the poll timer on unmount
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    chatRef.current?.scrollTo({ top: chatRef.current.scrollHeight });
  }, [turns]);

  function setUrlSid(id: string | null) {
    setSearchParams(id ? { sid: id } : {}, { replace: true });
  }

  // ---- unified event reducer: builds turns[] from the event stream. Used for
  // BOTH live polling and reload (feed it the whole log from offset 0). One path.
  function applyEvent(ev: LogEvent) {
    setTurns((prev) => {
      const next = [...prev];
      const last = () => next[next.length - 1];
      switch (ev.type) {
        case "turn_start":
          next.push({
            user: ev.user || "",
            images: (ev.images || []).map(
              (p) => "/api/file?path=" + encodeURIComponent(p) + "&raw=1",
            ),
            events: [],
            final: "",
            stats: null,
            streaming: true,
            liveOutput: "",
          });
          break;
        case "tool_call":
        case "tool_result":
        case "compaction":
        case "approval_request":
          if (last()) {
            const t = { ...last() };
            t.events = [...t.events, ev as unknown as ToolEvent];
            if (ev.type === "tool_result") t.liveOutput = ""; // settled; clear live
            next[next.length - 1] = t;
          }
          break;
        case "tool_progress":
          if (last()) {
            next[next.length - 1] = {
              ...last(),
              liveOutput: (last().liveOutput || "") + ev.chunk,
            };
          }
          break;
        case "final":
          if (last()) {
            next[next.length - 1] = {
              ...last(),
              final: ev.text,
              stats: { turns: ev.turns, tool_calls: ev.tool_calls, peak_tokens: ev.peak_tokens, timings: ev.timings },
              streaming: false,
              liveOutput: "",
            };
          }
          break;
        case "error":
          if (last()) {
            next[next.length - 1] = {
              ...last(),
              final: last().final || "[错误] " + ev.text,
              streaming: false,
              error: true,
              liveOutput: "",
            };
          }
          break;
        case "stopped":
          // User-initiated stop is a NORMAL action, not an error — render a
          // neutral note (no red error styling), keep any partial output.
          if (last()) {
            next[next.length - 1] = {
              ...last(),
              final: last().final || "⏹ 已停止",
              streaming: false,
              liveOutput: "",
            };
          }
          break;
        case "over_limit":
          // Context can't be fit even after micro + truncation. A clean terminal
          // outcome, not a crash — render the notice with warning styling.
          if (last()) {
            next[next.length - 1] = {
              ...last(),
              final: last().final || "⚠ " + ev.text,
              streaming: false,
              error: true,
              liveOutput: "",
            };
          }
          break;
        case "turn_end":
          if (last() && last().streaming) {
            next[next.length - 1] = { ...last(), streaming: false, liveOutput: "" };
          }
          break;
      }
      return next;
    });
  }

  // ---- polling loop: pulls new events for the active session until !running ----
  function stopPolling() {
    pollingRef.current = false;
    if (pollTimerRef.current !== null) {
      window.clearTimeout(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }

  async function pollOnce(sid: string): Promise<boolean> {
    const page = await fetchEvents(sid, offsetRef.current);
    if (pollSidRef.current !== sid) return false; // session switched mid-flight
    page.events.forEach(applyEvent);
    offsetRef.current = page.offset;
    setBusy(page.running);
    return page.running;
  }

  function startPolling(sid: string) {
    if (pollingRef.current) return;
    pollingRef.current = true;
    let drains = 0; // keep polling a couple times after running flips false
    const tick = async () => {
      if (!pollingRef.current || pollSidRef.current !== sid) return;
      let running = true;
      try {
        running = await pollOnce(sid);
      } catch {
        /* transient network error — keep polling */
      }
      if (!running) {
        drains += 1;
        if (drains > 2) {
          stopPolling();
          refreshSessions();
          return;
        }
      } else {
        drains = 0;
      }
      pollTimerRef.current = window.setTimeout(tick, POLL_MS);
    };
    tick();
  }

  async function openSession(id: string) {
    stopPolling();
    setSessionId(id);
    setUrlSid(id);
    pollSidRef.current = id;
    offsetRef.current = 0;
    setTurns([]);
    refreshSessions();
    // Prefer the append-only event log (live == reload, one path). But sessions
    // created before the event-log refactor — or any whose log is absent — only
    // have <id>.json; fall back to rendering its settled turns[] so old sessions
    // aren't blank. If the log has content (or the turn is running), the poller
    // owns the render.
    const page = await fetchEvents(id, 0);
    if (pollSidRef.current !== id) return; // switched away mid-fetch
    if (page.events.length === 0 && !page.running) {
      const rec = await getSession(id);
      if (pollSidRef.current !== id) return;
      if (rec && Array.isArray(rec.turns) && rec.turns.length > 0) {
        setTurns(
          rec.turns.map((t) => ({
            user: t.user,
            images: ((t as { images?: string[] }).images || []).map(
              (p) => "/api/file?path=" + encodeURIComponent(p) + "&raw=1",
            ),
            events: t.events || [],
            final: t.final,
            stats: t.stats,
            streaming: false,
          })),
        );
      }
      return; // nothing live to poll
    }
    // Apply what we just fetched, then keep polling from the new offset.
    page.events.forEach(applyEvent);
    offsetRef.current = page.offset;
    setBusy(page.running);
    if (page.running) startPolling(id);
  }

  function newChat() {
    if (busy) return;
    stopPolling();
    pollSidRef.current = null;
    offsetRef.current = 0;
    setSessionId(null);
    setTurns([]);
    setUrlSid(null);
  }

  async function onDeleteSession(id: string, title: string) {
    const ok = await confirm({
      title: "删除会话",
      message: `「${title || id}」将被永久删除，此操作不可撤销。`,
      confirmLabel: "删除",
    });
    if (!ok) return;
    await deleteSession(id);
    if (id === sessionId) newChat();
    refreshSessions();
  }

  async function send(text: string, images: string[] = []) {
    setBusy(true);
    const res = await startChat(sessionId, text, images);
    if (!res.started) {
      setBusy(false);
      return; // a turn is already running for this session
    }
    const sid = res.session_id;
    if (sid !== sessionId) {
      setSessionId(sid);
      setUrlSid(sid);
    }
    // A brand-new session starts from offset 0; an existing one continues from the
    // current offset. The poll's turn_start event creates the turn (live==reload).
    if (pollSidRef.current !== sid) {
      pollSidRef.current = sid;
      offsetRef.current = 0;
      setTurns([]);
    }
    startPolling(sid);
  }

  async function stop() {
    if (sessionId) await stopChat(sessionId);
    // keep polling so the stopped/turn_end lines render and busy clears
  }

  return (
    <div className="h-full flex">
      <Sidebar
        sessions={sessions}
        activeId={sessionId}
        onOpen={openSession}
        onNew={newChat}
        onDelete={onDeleteSession}
        onProfile={() => navigate(sessionId ? `/profile?sid=${sessionId}` : "/profile")}
      />

      <div className="flex-1 flex flex-col min-w-0 relative scanlines">
        <div
          ref={chatRef}
          className={
            turns.length === 0
              ? "flex-1 overflow-y-auto px-5 pt-16 pb-0"  // empty: top padding, logo divider flows above input
              : "flex-1 overflow-y-auto px-5 pt-6 pb-0"    // chat: scrollable, top padding
          }
        >
          <div className="max-w-3xl mx-auto w-full">
            {turns.length === 0 && <EmptyState onPick={send} />}
            {turns.map((t, i) => (
              <div key={i} className="mb-7">
                {/* user */}
                <div className="mb-3 flex flex-col items-end gap-2">
                  {t.images && t.images.length > 0 && (
                    <div className="flex flex-wrap gap-2 justify-end max-w-[85%]">
                      {t.images.map((src, k) => (
                        <img
                          key={k}
                          src={src}
                          alt=""
                          className="max-h-48 rounded-xl border border-term-border"
                        />
                      ))}
                    </div>
                  )}
                  {t.user && (
                    <div className="bg-term-accent/15 border border-term-accent/25 rounded-2xl rounded-tr-sm px-4 py-2.5 max-w-[85%] whitespace-pre-wrap">
                      {t.user}
                    </div>
                  )}
                </div>
                {/* assistant */}
                <div>
                  <ToolSteps events={t.events} liveOutput={t.streaming ? t.liveOutput : ""} sessionId={sessionId} />
                  {t.streaming && !t.final && (
                    <div className="text-sm text-term-muted animate-pulse">思考中…</div>
                  )}
                  {t.final && (
                    <div
                      className={`prose-term ${t.error ? "text-term-down" : ""}`}
                      style={{ lineHeight: 1.7 }}
                    >
                      <ReactMarkdown remarkPlugins={[remarkGfm]} components={MD_COMPONENTS}>{t.final}</ReactMarkdown>
                    </div>
                  )}
                  {!t.streaming && t.final && !t.error && (
                    <References refs={extractReferences(t.events)} />
                  )}
                  {t.stats && t.stats.turns !== undefined && (
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] num mt-2.5 text-term-faint">
                      <Metric label="轮次" value={`${t.stats.turns}`} />
                      <Metric label="工具" value={`${t.stats.tool_calls}`} />
                      <Metric label="峰值" value={`${t.stats.peak_tokens}t`} />
                      {t.stats.timings && (t.stats.timings.decode_tps || t.stats.timings.prefill_tps) && (
                        <>
                          <Metric label="prefill" value={`${Math.round(t.stats.timings.prefill_tps ?? 0)} t/s`} accent />
                          <Metric label="decode" value={`${Math.round(t.stats.timings.decode_tps ?? 0)} t/s`} accent />
                          {t.stats.timings.ttft_ms != null && (
                            <Metric label="首字" value={`${Math.round(t.stats.timings.ttft_ms)}ms`} />
                          )}
                          {t.stats.timings.cached_tokens ? (
                            <Metric label="缓存" value={`${t.stats.timings.cached_tokens}`} />
                          ) : null}
                        </>
                      )}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="border-t border-term-border">
          <Composer busy={busy} onSend={send} onStop={stop} />
        </div>

        {/* Floating Skill marketplace button — navigates to the Skills page,
            carrying the current session id so closing it returns here (not a
            fresh chat). */}
        <button
          onClick={() => navigate(sessionId ? `/skills?sid=${sessionId}` : "/skills")}
          className="group absolute right-5 bottom-28 z-10 flex items-center gap-2 rounded-full bg-term-panel2 border border-term-border text-term-muted hover:text-term-accent hover:border-term-accent/50 shadow-lg shadow-black/30 transition-all px-3 h-11"
        >
          <IconGrid className="w-[18px] h-[18px] shrink-0" />
          <span className="max-w-0 overflow-hidden whitespace-nowrap text-[13px] font-medium opacity-0 group-hover:max-w-[120px] group-hover:opacity-100 transition-all duration-200">
            Skill 广场
          </span>
        </button>
      </div>
      <ConfirmDialog {...dialog} />
    </div>
  );
}

// Terminal-style welcome screen for an empty chat — a boot banner, a blinking
// prompt, and clickable example commands that fire a query immediately.
const EXAMPLES = [
  "帮我整理一下今天的待办，按优先级排",
  "把这段会议记录总结成要点和行动项",
  "用量化模型预测茅台未来走势",
  "查一下洋河最近的一致预期和评级",
];

function EmptyState({ onPick }: { onPick: (q: string) => void }) {
  let step = 0;
  const delay = () => ({ animationDelay: `${step++ * 80}ms` });
  return (
    <div className="font-mono">
      <div className="boot-line text-[11px] text-term-faint tracking-widest mb-3" style={delay()}>
        MANO·ALTO · 端侧私人助手
      </div>
      <h2
        className="boot-line cursor-blink text-3xl font-semibold text-term-text leading-tight mb-3"
        style={delay()}
      >
        准备就绪
      </h2>
      <p className="boot-line text-sm text-term-muted mb-8" style={delay()}>
        <span className="text-term-up">$</span> 说说你想做什么，agent 会自主调用工具、分析、给出结果。
      </p>

      <div className="boot-line grid grid-cols-1 sm:grid-cols-2 gap-2.5" style={delay()}>
        {EXAMPLES.map((q) => (
          <button
            key={q}
            onClick={() => onPick(q)}
            className="group text-left flex items-start gap-2.5 rounded-lg border border-term-border bg-term-panel hover:border-term-accent/40 hover:bg-term-panel2 px-3.5 py-3 transition"
          >
            <span className="text-term-accent select-none mt-px">&gt;</span>
            <span className="text-[13px] text-term-muted group-hover:text-term-text transition leading-relaxed">
              {q}
            </span>
          </button>
        ))}
      </div>

      {/* Dark logo divider between examples and input */}
      <div className="boot-line flex justify-center mt-8 mb-2" style={delay()}>
        <img src="/mano-alto-logo-gray.svg" alt="MANO·ALTO" className="w-full max-w-[340px] opacity-30" />
      </div>
    </div>
  );
}

// A labeled metric chip for the per-turn status bar (terminal gauge style).
function Metric({ label, value, accent }: { label: string; value: string; accent?: boolean }) {
  return (
    <span className="inline-flex items-baseline gap-1">
      <span className="text-term-faint/70">{label}</span>
      <span className={accent ? "text-term-accent" : "text-term-muted"}>{value}</span>
    </span>
  );
}
