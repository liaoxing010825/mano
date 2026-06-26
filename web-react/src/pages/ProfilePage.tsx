import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { getProfile, submitOnboarding, type OnboardingAnswers } from "../api";
import { PROFILE_GROUPS as GROUPS } from "../profileFields";
import { IconClose } from "../icons";

// Editable long-term profile. Same fields as first-run onboarding, but reachable
// any time and pre-filled with the current answers (parsed back from
// ~/.mano-alto/memory/user.md). Saving rewrites user.md, which is injected into
// every NEW session's system prompt. Fields are split into tabs (关于我 / 关于 Agent).
export default function ProfilePage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const sid = searchParams.get("sid");
  const backToChat = () => navigate(sid ? `/?sid=${sid}` : "/");

  const [answers, setAnswers] = useState<OnboardingAnswers>({});
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [saved, setSaved] = useState(false);
  const [activeTab, setActiveTab] = useState(GROUPS[0].id);

  useEffect(() => {
    getProfile()
      .then((r) => setAnswers(r.answers || {}))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  function set(key: keyof OnboardingAnswers, v: string) {
    setAnswers((prev) => ({ ...prev, [key]: v }));
    setSaved(false);
  }

  async function save() {
    setBusy(true);
    const hasAny = Object.values(answers).some((v) => (v || "").trim());
    // Reuse the onboarding submit (writes user.md). Empty -> clears to no memory.
    await submitOnboarding(hasAny ? answers : {});
    setBusy(false);
    setSaved(true);
  }

  const activeGroup = GROUPS.find((g) => g.id === activeTab) ?? GROUPS[0];

  return (
    <div className="h-full overflow-hidden bg-term-bg scanlines flex items-center justify-center p-6">
      <div className="w-full max-w-2xl max-h-[88vh] flex flex-col rounded-2xl border border-term-border bg-term-panel shadow-2xl shadow-black/40 overflow-hidden font-mono">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-term-border">
          <div className="min-w-0">
            <div className="flex items-baseline gap-2">
              <span className="text-[12px] text-term-faint tracking-widest">MANO·ALTO</span>
              <span className="text-term-accent select-none">/</span>
              <span className="text-[15px] text-term-text font-semibold">profile</span>
            </div>
            <div className="text-xs text-term-muted mt-0.5">
              长期记忆，注入每个新会话（仅对新会话生效）
            </div>
          </div>
          <button
            onClick={backToChat}
            className="text-term-muted hover:text-term-text flex items-center gap-1.5 text-sm shrink-0"
          >
            <IconClose className="w-5 h-5" /> 返回
          </button>
        </div>

        {/* Tabs */}
        <div className="flex items-center gap-1 px-6 pt-4 border-b border-term-border">
          {GROUPS.map((g) => {
            const active = g.id === activeTab;
            return (
              <button
                key={g.id}
                onClick={() => setActiveTab(g.id)}
                className={
                  "px-4 py-2 text-[13px] rounded-t-md border-b-2 -mb-px transition " +
                  (active
                    ? "border-term-accent text-term-accent bg-term-accent/10"
                    : "border-transparent text-term-muted hover:text-term-text")
                }
              >
                {g.tab}
              </button>
            );
          })}
        </div>

        {/* Fields (active tab only) */}
        <div className="flex-1 overflow-y-auto px-6 py-6">
          {loading ? (
            <div className="text-sm text-term-muted">加载中…</div>
          ) : (
            <div className="space-y-7">
              {activeGroup.fields.map((f) => (
                <div key={f.key}>
                  <div className="flex items-baseline gap-2 mb-2">
                    <span className="text-term-accent select-none">&gt;</span>
                    <span className="text-[13px] text-term-accent">{f.prompt}</span>
                    <span className="text-xs text-term-muted">— {f.label}</span>
                  </div>
                  <textarea
                    rows={2}
                    value={answers[f.key] || ""}
                    onChange={(e) => set(f.key, e.target.value)}
                    placeholder={f.placeholder}
                    className="w-full resize-none rounded-md bg-term-panel2 border border-term-border focus:border-term-accent/70 focus:ring-1 focus:ring-term-accent/25 outline-none px-3.5 py-2.5 text-sm text-term-text placeholder:text-term-faint/70 transition leading-relaxed"
                  />
                </div>
              ))}
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="flex items-center justify-between px-6 py-3.5 border-t border-term-border">
          <span className="text-xs text-term-faint">
            仅保存在本机 ~/.mano-alto，不会上传
          </span>
          <div className="flex items-center gap-4">
            {saved && <span className="text-xs text-term-up">已保存 ✓</span>}
            <button
              disabled={busy || loading}
              onClick={save}
              className="rounded-lg bg-term-accent/15 text-term-accent border border-term-accent/40 hover:bg-term-accent/25 h-9 px-5 text-[13px] font-medium disabled:opacity-50 transition"
            >
              {busy ? "保存中…" : "保存"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
