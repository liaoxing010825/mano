import { useEffect, useState } from "react";
import {
  listSkills,
  uploadSkill,
  deleteSkill,
  toggleSkill,
  type SkillSummary,
} from "../api";
import { IconClose, IconTrash } from "../icons";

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

export default function SkillModal({ onClose }: { onClose: () => void }) {
  const [skills, setSkills] = useState<SkillSummary[]>([]);

  async function refresh() {
    setSkills(await listSkills());
  }
  useEffect(() => {
    refresh();
  }, []);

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
    <div
      className="fixed inset-0 bg-black/60 flex items-center justify-center z-50"
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="bg-term-panel border border-term-border rounded-2xl w-[760px] max-w-[94vw] max-h-[82vh] flex flex-col">
        <div className="flex items-center justify-between px-5 py-3.5 border-b border-term-border">
          <div>
            <span className="font-semibold">Skill 广场</span>
            <span className="ml-2 text-xs text-term-muted">
              开关控制是否注入给 agent（仅对新会话生效）
            </span>
          </div>
          <button onClick={onClose} className="text-term-muted hover:text-term-text">
            <IconClose className="w-5 h-5" />
          </button>
        </div>
        <div className="p-4 overflow-y-auto">
          <label className="block w-full text-center bg-term-accent/15 text-term-accent border border-term-accent/30 rounded-lg py-2 text-sm font-medium cursor-pointer hover:bg-term-accent/25 mb-4">
            + 上传 Skill（.md / .zip）
            <input type="file" accept=".md,.zip" className="hidden" onChange={onUpload} />
          </label>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {skills.map((s) => (
              <div
                key={s.name}
                className={`flex flex-col border rounded-xl p-3 transition-opacity ${
                  s.enabled
                    ? "border-term-border"
                    : "border-term-border opacity-50"
                }`}
              >
                <div className="flex items-start gap-2">
                  <div className="flex-1 min-w-0">
                    <div className="font-medium truncate">{s.name}</div>
                    <div className="flex flex-wrap gap-1.5 mt-1">
                      <span
                        className={`text-[11px] px-1.5 py-0.5 rounded ${
                          s.source === "builtin"
                            ? "bg-term-accent/15 text-term-accent"
                            : "bg-term-up/15 text-term-up"
                        }`}
                      >
                        {s.source === "builtin" ? "内置" : "用户"}
                      </span>
                      {s.runnable && (
                        <span className="text-[11px] px-1.5 py-0.5 rounded bg-term-warn/15 text-term-warn">
                          可执行
                        </span>
                      )}
                    </div>
                  </div>
                  <Toggle on={s.enabled} onClick={() => onToggle(s)} />
                </div>
                <div className="text-xs text-term-muted mt-2 flex-1">
                  {s.description}
                </div>
                {s.source === "user" && (
                  <button
                    onClick={() => onDelete(s.name)}
                    className="self-end mt-2 text-term-down/80 hover:text-term-down border border-term-border hover:border-term-down rounded-md px-2 py-1 text-xs flex items-center gap-1"
                  >
                    <IconTrash className="w-3.5 h-3.5" /> 删除
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
