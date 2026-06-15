import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  listSkills,
  uploadSkill,
  deleteSkill,
  toggleSkill,
  type SkillSummary,
} from "../api";
import { IconClose, IconTrash, IconUpload } from "../icons";

function fileToB64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const buf = reader.result as ArrayBuffer;
      const bytes = new Uint8Array(buf);
      let bin = "";
      for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
      resolve(btoa(bin));
    };
    reader.onerror = reject;
    reader.readAsArrayBuffer(file);
  });
}

/** A compact iOS-style toggle switch. */
function Toggle({ on, onClick }: { on: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      role="switch"
      aria-checked={on}
      className={`relative shrink-0 w-9 h-5 rounded-full transition-colors ${
        on ? "bg-term-up" : "bg-term-border"
      }`}
    >
      <span
        className={`absolute top-0.5 left-0.5 w-4 h-4 rounded-full bg-white transition-transform ${
          on ? "translate-x-4" : ""
        }`}
      />
    </button>
  );
}

export default function SkillsPage() {
  const navigate = useNavigate();
  const [skills, setSkills] = useState<SkillSummary[]>([]);

  async function refresh() {
    setSkills(await listSkills());
  }
  useEffect(() => {
    refresh();
  }, []);

  const enabledCount = skills.filter((s) => s.enabled).length;

  async function onUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const kind = file.name.toLowerCase().endsWith(".zip") ? "zip" : "md";
    const b64 = await fileToB64(file);
    const res = await uploadSkill(file.name, kind, b64);
    if (!res.ok) alert("添加失败: " + (res.error || "unknown"));
    e.target.value = "";
    refresh();
  }

  async function onDelete(name: string) {
    if (!confirm(`删除 skill「${name}」？`)) return;
    const res = await deleteSkill(name);
    if (!res.ok) alert("删除失败: " + (res.message || "unknown"));
    refresh();
  }

  async function onToggle(s: SkillSummary) {
    const next = !s.enabled;
    // Optimistic update; roll back on failure.
    setSkills((prev) =>
      prev.map((x) => (x.name === s.name ? { ...x, enabled: next } : x)),
    );
    const res = await toggleSkill(s.name, next);
    if (!res.ok) {
      alert("切换失败: " + (res.message || "unknown"));
      setSkills((prev) =>
        prev.map((x) => (x.name === s.name ? { ...x, enabled: s.enabled } : x)),
      );
    }
  }

  return (
    <div className="h-full overflow-hidden bg-term-bg scanlines flex items-center justify-center p-6">
      {/* One bounded panel — not full-bleed (avoids the empty-page feel), not a
          tiny modal. Fills most of the viewport with margin showing the bg. */}
      <div className="w-full max-w-5xl h-[88vh] flex flex-col rounded-2xl border border-term-border bg-term-panel shadow-2xl shadow-black/40 overflow-hidden font-mono">
        {/* Header: brand + command title inside the panel */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-term-border">
          <div className="min-w-0">
            <div className="flex items-baseline gap-2">
              <span className="text-[12px] text-term-faint tracking-widest">MANO·ALTO</span>
              <span className="text-term-accent select-none">/</span>
              <span className="text-[15px] text-term-text font-semibold">skills</span>
              <span className="text-[11px] text-term-faint">
                {enabledCount}/{skills.length} 启用
              </span>
            </div>
            <div className="text-xs text-term-muted mt-0.5">
              开关控制是否注入给 agent（仅对新会话生效）
            </div>
          </div>
          <button
            onClick={() => navigate("/")}
            className="text-term-muted hover:text-term-text flex items-center gap-1.5 text-sm shrink-0"
          >
            <IconClose className="w-5 h-5" /> 返回
          </button>
        </div>

        {/* Cards (scroll inside the panel) */}
        <div className="flex-1 overflow-y-auto px-6 py-5">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3.5">
            {skills.map((s, i) => (
              <div
                key={s.name}
                className={`boot-line group relative flex flex-col overflow-hidden rounded-xl border bg-term-panel2 pl-4 pr-3 py-3 transition-all ${
                  s.enabled
                    ? "border-term-border hover:border-term-accent/40"
                    : "border-term-border/60 opacity-55 hover:opacity-80"
                }`}
                style={{ animationDelay: `${i * 55}ms` }}
              >
                {/* left status bar: accent when on, faint when off */}
                <span
                  className={`absolute left-0 top-0 bottom-0 w-1 transition-colors ${
                    s.enabled ? "bg-term-up" : "bg-term-border"
                  }`}
                />
                <div className="flex items-start gap-2">
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <span
                        className={`w-1.5 h-1.5 rounded-full shrink-0 ${
                          s.enabled ? "bg-term-up" : "bg-term-faint"
                        }`}
                      />
                      <span className="font-mono font-medium text-term-text truncate">
                        {s.name}
                      </span>
                    </div>
                    <span
                      className={`inline-block mt-1.5 text-[10px] font-mono px-1.5 py-0.5 rounded ${
                        s.source === "builtin"
                          ? "bg-term-accent/15 text-term-accent"
                          : "bg-term-up/15 text-term-up"
                      }`}
                    >
                      {s.source === "builtin" ? "内置" : "用户"}
                    </span>
                  </div>
                  <Toggle on={s.enabled} onClick={() => onToggle(s)} />
                </div>
                <div className="text-xs text-term-muted mt-2.5 flex-1 leading-relaxed line-clamp-3">
                  {s.description}
                </div>
                {s.source === "user" && (
                  <button
                    onClick={() => onDelete(s.name)}
                    className="self-end mt-2.5 text-term-faint hover:text-term-down rounded-md px-1.5 py-1 text-xs flex items-center gap-1 opacity-0 group-hover:opacity-100 transition"
                  >
                    <IconTrash className="w-3.5 h-3.5" /> 删除
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>

        {/* Footer: upload action lives in the panel (not a floating FAB) */}
        <div className="flex items-center justify-between px-6 py-3.5 border-t border-term-border">
          <span className="text-xs text-term-faint">
            上传单个 SKILL.md 或打包的 .zip
          </span>
          <label className="flex items-center gap-2 rounded-lg bg-term-accent/15 text-term-accent border border-term-accent/40 hover:bg-term-accent/25 cursor-pointer h-9 px-4 transition text-[13px] font-medium">
            <IconUpload className="w-[16px] h-[16px] shrink-0" />
            上传 Skill
            <input type="file" accept=".md,.zip" className="hidden" onChange={onUpload} />
          </label>
        </div>
      </div>
    </div>
  );
}
