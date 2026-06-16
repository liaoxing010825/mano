import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import Sidebar from "../components/Sidebar";
import Composer from "../components/Composer";
import ToolSteps from "../components/ToolSteps";
import References from "../components/References";
import ConfirmDialog, { useConfirm } from "../components/ConfirmDialog";
import { extractReferences } from "../references";
import { IconGrid } from "../icons";
import {
  listSessions,
  getSession,
  deleteSession,
  streamChat,
  type SessionSummary,
  type ToolEvent,
  type TurnStats,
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
}

export default function ChatPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [busy, setBusy] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const chatRef = useRef<HTMLDivElement>(null);
  const { confirm, dialog } = useConfirm();

  function refreshSessions() {
    listSessions().then(setSessions).catch(() => {});
  }
  useEffect(() => {
    refreshSessions();
    const sid = searchParams.get("sid");
    if (sid) openSession(sid);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    chatRef.current?.scrollTo({ top: chatRef.current.scrollHeight });
  }, [turns]);

  function setUrlSid(id: string | null) {
    setSearchParams(id ? { sid: id } : {}, { replace: true });
  }

  async function openSession(id: string) {
    if (busy) return;
    setSessionId(id);
    setUrlSid(id);
    const rec = await getSession(id);
    if (!rec) {
      setTurns([]);
      return;
    }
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
    refreshSessions();
  }

  function newChat() {
    if (busy) return;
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
    // optimistic: append the user's turn with an empty streaming assistant slot
    setTurns((prev) => [
      ...prev,
      { user: text, images, events: [], final: "", stats: null, streaming: true },
    ]);
    const ac = new AbortController();
    abortRef.current = ac;
    try {
      await streamChat(
        sessionId,
        text,
        (ev) => {
          if (ev.type === "session") {
            setSessionId(ev.session_id);
            setUrlSid(ev.session_id);
          } else if (ev.type === "tool_call" || ev.type === "tool_result" || ev.type === "compaction") {
            setTurns((prev) => {
              const next = [...prev];
              const last = { ...next[next.length - 1] };
              last.events = [...last.events, ev as ToolEvent];
              next[next.length - 1] = last;
              return next;
            });
          } else if (ev.type === "final") {
            setTurns((prev) => {
              const next = [...prev];
              next[next.length - 1] = {
                ...next[next.length - 1],
                final: ev.text,
                stats: { turns: ev.turns, tool_calls: ev.tool_calls, peak_tokens: ev.peak_tokens, timings: ev.timings },
                streaming: false,
              };
              return next;
            });
          } else if (ev.type === "error") {
            setTurns((prev) => {
              const next = [...prev];
              next[next.length - 1] = {
                ...next[next.length - 1],
                final: "[错误] " + ev.text,
                streaming: false,
                error: true,
              };
              return next;
            });
          }
        },
        ac.signal,
        images,
      );
    } catch (e) {
      setTurns((prev) => {
        const next = [...prev];
        const last = next[next.length - 1];
        if (last && last.streaming) {
          next[next.length - 1] = { ...last, final: "[请求失败] " + e, streaming: false, error: true };
        }
        return next;
      });
    }
    abortRef.current = null;
    setBusy(false);
    refreshSessions();
  }

  function stop() {
    abortRef.current?.abort();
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
        <div ref={chatRef} className="flex-1 overflow-y-auto px-5 py-6">
          <div className="max-w-3xl mx-auto">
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
                  <ToolSteps events={t.events} />
                  {t.streaming && !t.final && (
                    <div className="text-sm text-term-muted animate-pulse">思考中…</div>
                  )}
                  {t.final && (
                    <div
                      className={`prose-term ${t.error ? "text-term-down" : ""}`}
                      style={{ lineHeight: 1.7 }}
                    >
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{t.final}</ReactMarkdown>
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
    <div className="font-mono mt-[14vh] mb-8">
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
