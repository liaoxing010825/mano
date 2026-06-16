import type { SessionSummary } from "../api";
import { IconTrash, IconPlus, IconUser } from "../icons";

export default function Sidebar({
  sessions,
  activeId,
  onOpen,
  onNew,
  onDelete,
  onProfile,
}: {
  sessions: SessionSummary[];
  activeId: string | null;
  onOpen: (id: string) => void;
  onNew: () => void;
  onDelete: (id: string, title: string) => void;
  onProfile: () => void;
}) {
  return (
    <aside className="w-[260px] shrink-0 border-r border-term-border bg-term-panel flex flex-col">
      <div className="p-4 border-b border-term-border">
        <div className="flex items-center gap-2">
          <span className="relative flex h-2 w-2">
            <span className="absolute inline-flex h-full w-full rounded-full bg-term-up opacity-60 animate-ping" />
            <span className="relative inline-flex h-2 w-2 rounded-full bg-term-up" />
          </span>
          <h1 className="text-[15px] font-semibold tracking-wide">MANO·ALTO</h1>
          <span className="text-[10px] text-term-faint tracking-widest font-mono">AGENT</span>
        </div>
        <div className="text-xs text-term-muted mt-1">端侧私人助手</div>
        <button
          onClick={onNew}
          className="mt-3 w-full flex items-center justify-center gap-1.5 bg-term-accent/15 text-term-accent border border-term-accent/30 rounded-lg py-2 text-sm font-medium hover:bg-term-accent/25 transition"
        >
          <IconPlus className="w-4 h-4" /> 新会话
        </button>
      </div>

      <div className="flex-1 overflow-y-auto p-2">
        {sessions.length === 0 && (
          <div className="text-xs text-term-faint px-2 py-3">暂无历史会话</div>
        )}
        {sessions.map((s) => (
          <div
            key={s.session_id}
            className={`group flex items-center gap-1.5 px-2.5 py-2 rounded-lg mb-1 cursor-pointer ${
              s.session_id === activeId
                ? "bg-term-panel2 border border-term-accent/40"
                : "hover:bg-term-panel2 border border-transparent"
            }`}
          >
            <div className="flex-1 min-w-0" onClick={() => onOpen(s.session_id)}>
              <div className="text-[13px] truncate">{s.title || "(未命名)"}</div>
              <div className="text-[11px] text-term-faint num mt-0.5">
                {(s.updated_at || "").replace("T", " ")} · {s.turn_count}轮
              </div>
            </div>
            <button
              title="删除会话"
              onClick={(e) => {
                e.stopPropagation();
                onDelete(s.session_id, s.title);
              }}
              className="shrink-0 w-6 h-6 rounded-md flex items-center justify-center text-term-faint opacity-0 group-hover:opacity-100 hover:bg-term-down/15 hover:text-term-down transition"
            >
              <IconTrash className="w-[15px] h-[15px]" />
            </button>
          </div>
        ))}
      </div>

      {/* Profile (long-term memory) — clickable footer */}
      <div className="p-2 border-t border-term-border">
        <button
          onClick={onProfile}
          className="w-full flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-term-muted hover:bg-term-panel2 hover:text-term-text transition"
        >
          <span className="shrink-0 w-7 h-7 rounded-full bg-term-accent/15 text-term-accent flex items-center justify-center">
            <IconUser className="w-4 h-4" />
          </span>
          <div className="flex-1 min-w-0 text-left">
            <div className="text-[13px]">我的画像</div>
            <div className="text-[11px] text-term-faint">编辑长期记忆</div>
          </div>
        </button>
      </div>
    </aside>
  );
}
