import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { submitOnboarding, type OnboardingAnswers } from "../api";

// First-run onboarding, styled as a terminal "init" sequence (the app is a
// financial-research *terminal*, so we lean into that identity rather than a
// generic centered card). Answers become the long-term `user` memory
// (~/.mano-alto/memory/user.md), injected into every new session. Skippable.
const FIELDS: {
  key: keyof OnboardingAnswers;
  prompt: string;
  label: string;
  placeholder: string;
}[] = [
  {
    key: "about_user",
    prompt: "whoami",
    label: "你是谁？职业、日常工作、专长或兴趣",
    placeholder: "证券研究员，平时做行业分析，也爱整理读书笔记",
  },
  {
    key: "about_assistant",
    prompt: "assistant --style",
    label: "希望助手怎么帮你？工作方式 / 沟通风格",
    placeholder: "先给结论再给数据，不要寒暄",
  },
  {
    key: "preferences",
    prompt: "set --prefs",
    label: "输出偏好：格式、详略等",
    placeholder: "对比尽量用表格；数字带单位",
  },
];

export default function OnboardingPage({ onDone }: { onDone: () => void }) {
  const navigate = useNavigate();
  const [answers, setAnswers] = useState<OnboardingAnswers>({});
  const [busy, setBusy] = useState(false);

  function set(key: keyof OnboardingAnswers, v: string) {
    setAnswers((prev) => ({ ...prev, [key]: v }));
  }

  async function finish(save: boolean) {
    setBusy(true);
    const hasAny = Object.values(answers).some((v) => (v || "").trim());
    await submitOnboarding(save && hasAny ? answers : null);
    onDone();
    navigate("/", { replace: true });
  }

  // base index for staggered reveal delays
  let step = 0;
  const delay = () => ({ animationDelay: `${step++ * 90}ms` });

  return (
    <div className="h-full overflow-y-auto bg-term-bg scanlines">
      <div className="min-h-full flex items-center justify-center px-6 py-12">
        <div className="w-full max-w-2xl font-mono">
          {/* boot header */}
          <div className="boot-line text-[11px] text-term-faint tracking-widest mb-6" style={delay()}>
            MANO·ALTO · 端侧私人助手 v1
          </div>

          <h1
            className="boot-line cursor-blink text-2xl sm:text-3xl font-semibold text-term-text leading-tight mb-3"
            style={delay()}
          >
            初始化你的工作画像
          </h1>
          <p className="boot-line text-sm text-term-muted leading-relaxed mb-10" style={delay()}>
            <span className="text-term-up">$</span> 助手会长期记住以下信息并据此调整。
            全部可选 —— 直接 <span className="text-term-text">跳过</span> 也行，之后随时补充。
          </p>

          {/* fields as terminal prompts */}
          <div className="space-y-7">
            {FIELDS.map((f) => (
              <div key={f.key} className="boot-line" style={delay()}>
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
                  className="w-full resize-none rounded-md bg-term-panel border border-term-border focus:border-term-accent/70 focus:ring-1 focus:ring-term-accent/25 outline-none px-3.5 py-2.5 text-sm text-term-text placeholder:text-term-faint/70 transition leading-relaxed"
                />
              </div>
            ))}
          </div>

          {/* actions */}
          <div className="boot-line flex items-center justify-between mt-10" style={delay()}>
            <span className="text-xs text-term-faint">
              仅保存在本机 ~/.mano-alto，不会上传
            </span>
            <div className="flex items-center gap-5">
              <button
                disabled={busy}
                onClick={() => finish(false)}
                className="text-sm text-term-muted hover:text-term-text disabled:opacity-50 transition"
              >
                跳过
              </button>
              <button
                disabled={busy}
                onClick={() => finish(true)}
                className="group rounded-md bg-term-accent/15 text-term-accent border border-term-accent/40 hover:bg-term-accent/25 px-5 py-2 text-sm font-medium disabled:opacity-50 transition"
              >
                {busy ? "保存中…" : <>保存并进入 <span className="text-term-accent/70 group-hover:translate-x-0.5 inline-block transition-transform">→</span></>}
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
