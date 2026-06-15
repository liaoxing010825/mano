import { useRef, useState } from "react";
import { IconMic, IconSend, IconStop, IconSpinner, IconImage } from "../icons";
import { transcribe, prewarmVoice } from "../api";

// Cap voice recording length: voice input is for short commands, not long
// dictation, and long audio inflates the ASR daemon's peak memory (a 3-min clip
// pushes it to ~6G vs ~3G for a 30s clip).
const MAX_RECORD_MS = 30_000;


// Turn a getUserMedia failure into an actionable message that tells the user
// exactly where to fix it (macOS system privacy vs. browser site permission vs.
// insecure origin vs. no device).
function micErrorHelp(e: Error): string {
  const name = e.name || "";
  const msg = e.message || "";
  // macOS system-level block (TCC): "Permission denied by system"
  if (name === "NotAllowedError" && /by system/i.test(msg)) {
    return (
      "麦克风被 macOS 系统拦截了。\n\n" +
      "请到「系统设置 → 隐私与安全性 → 麦克风」里，打开你浏览器（如 Google Chrome）的开关，" +
      "然后完全退出浏览器（Cmd+Q）再重新打开。"
    );
  }
  // User clicked "Block", or site-level permission denied
  if (name === "NotAllowedError" || name === "SecurityError") {
    return (
      "浏览器没有麦克风权限。\n\n" +
      "点击地址栏左侧的锁/权限图标 →「网站设置」→ 把「麦克风」改为「允许」，然后刷新页面。"
    );
  }
  // No microphone hardware
  if (name === "NotFoundError" || name === "DevicesNotFoundError") {
    return "没有检测到麦克风设备，请确认麦克风已连接。";
  }
  // Mic busy / hardware error
  if (name === "NotReadableError" || name === "TrackStartError") {
    return "麦克风被其他程序占用（如会议软件），请先关闭它们再试。";
  }
  // Non-secure origin (http on a LAN IP, not localhost)
  if (!window.isSecureContext) {
    return (
      "当前页面不是安全来源，浏览器禁止使用麦克风。\n\n" +
      "请用 http://127.0.0.1:8800 或 http://localhost:8800 访问（不要用局域网 IP）。"
    );
  }
  return "无法访问麦克风：" + (msg || name || "未知错误");
}

export default function Composer({
  busy,
  onSend,
  onStop,
}: {
  busy: boolean;
  onSend: (text: string, images: string[]) => void;
  onStop: () => void;
}) {
  const [text, setText] = useState("");
  const taRef = useRef<HTMLTextAreaElement>(null);
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const recRef = useRef<MediaRecorder | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const capTimerRef = useRef<number | null>(null);
  const [images, setImages] = useState<string[]>([]); // data URLs of attached images
  const fileRef = useRef<HTMLInputElement>(null);

  function grow() {
    const ta = taRef.current;
    if (!ta) return;
    ta.style.height = "auto";
    ta.style.height = Math.min(ta.scrollHeight, 200) + "px";
  }

  async function onPickImages(e: React.ChangeEvent<HTMLInputElement>) {
    const files = Array.from(e.target.files || []);
    for (const f of files) {
      if (!f.type.startsWith("image/")) continue;
      const dataUrl = await new Promise<string>((res) => {
        const r = new FileReader();
        r.onload = () => res(r.result as string);
        r.readAsDataURL(f);
      });
      setImages((prev) => [...prev, dataUrl]);
    }
    e.target.value = "";
  }

  function submit() {
    const t = text.trim();
    if ((!t && images.length === 0) || busy) return;
    onSend(t, images);
    setText("");
    setImages([]);
    requestAnimationFrame(grow);
  }

  async function toggleMic() {
    if (recording) {
      recRef.current?.stop();
      return;
    }
    // Spawn the ASR daemon now so its ~20s cold load overlaps with the user
    // granting mic access and speaking. Fire-and-forget; transcribe() ensures it
    // too. Fired before getUserMedia to win as much overlap as possible.
    prewarmVoice();
    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (e) {
      alert(micErrorHelp(e as Error));
      return;
    }
    chunksRef.current = [];
    const rec = new MediaRecorder(stream);
    recRef.current = rec;
    rec.ondataavailable = (e) => e.data.size > 0 && chunksRef.current.push(e.data);
    rec.onstop = async () => {
      if (capTimerRef.current !== null) {
        clearTimeout(capTimerRef.current);
        capTimerRef.current = null;
      }
      stream.getTracks().forEach((t) => t.stop());
      setRecording(false);
      setTranscribing(true);
      const blob = new Blob(chunksRef.current, { type: "audio/webm" });
      try {
        const res = await transcribe(blob);
        if (res.ok && res.text) {
          setText((prev) => (prev ? prev.trim() + " " : "") + res.text);
          requestAnimationFrame(grow);
          taRef.current?.focus();
        } else {
          alert("转写失败: " + (res.error || "空结果"));
        }
      } catch (e) {
        alert("转写请求失败: " + e);
      }
      setTranscribing(false);
    };
    rec.start();
    setRecording(true);
    // Cap recording at 30s: voice input is for short commands, and long audio
    // balloons the ASR daemon's peak memory. Auto-stop triggers onstop above.
    capTimerRef.current = window.setTimeout(() => {
      if (recRef.current && recRef.current.state !== "inactive") {
        recRef.current.stop();
      }
    }, MAX_RECORD_MS);
  }

  return (
    <div className="px-5 pt-3 pb-4">
      <div className="max-w-3xl mx-auto">
        {images.length > 0 && (
          <div className="flex flex-wrap gap-2 mb-2">
            {images.map((src, i) => (
              <div key={i} className="relative group">
                <img src={src} alt="" className="h-16 w-16 object-cover rounded-lg border border-term-border" />
                <button
                  onClick={() => setImages((prev) => prev.filter((_, j) => j !== i))}
                  className="absolute -top-1.5 -right-1.5 w-5 h-5 rounded-full bg-term-panel2 border border-term-border text-term-muted hover:text-term-down flex items-center justify-center text-xs"
                  title="移除"
                >
                  ×
                </button>
              </div>
            ))}
          </div>
        )}
        <div className="flex items-end gap-2 bg-term-panel border border-term-border rounded-3xl pl-4 pr-2 py-2 focus-within:border-term-accent/60 transition">
          <textarea
            ref={taRef}
            rows={1}
            value={text}
            onChange={(e) => {
              setText(e.target.value);
              grow();
            }}
            onKeyDown={(e) => {
              // While an IME is composing (Chinese/Japanese/Korean), Enter is
              // confirming a candidate — not sending. `isComposing` (or the
              // legacy keyCode 229) tells us to let the IME consume it.
              if (e.nativeEvent.isComposing || e.keyCode === 229) return;
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit();
              }
            }}
            placeholder="说点什么，或加张图让我看…"
            className="flex-1 bg-transparent resize-none outline-none py-1.5 leading-relaxed text-term-text placeholder:text-term-faint max-h-[200px]"
          />
          <div className="flex items-center gap-1.5 shrink-0">
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              multiple
              className="hidden"
              onChange={onPickImages}
            />
            <button
              onClick={() => fileRef.current?.click()}
              disabled={busy}
              title="添加图片"
              className="w-9 h-9 rounded-full flex items-center justify-center text-term-muted hover:bg-term-panel2 hover:text-term-text transition disabled:opacity-50"
            >
              <IconImage className="w-[19px] h-[19px]" />
            </button>
            <button
              onClick={toggleMic}
              disabled={transcribing}
              title="语音输入"
              className={`w-9 h-9 rounded-full flex items-center justify-center transition ${
                recording
                  ? "bg-term-down text-white animate-pulse"
                  : "text-term-muted hover:bg-term-panel2 hover:text-term-text"
              } disabled:opacity-50`}
            >
              {transcribing ? (
                <IconSpinner className="w-[19px] h-[19px] animate-spin" />
              ) : recording ? (
                <IconStop className="w-[18px] h-[18px]" />
              ) : (
                <IconMic className="w-[19px] h-[19px]" />
              )}
            </button>
            <button
              onClick={busy ? onStop : submit}
              title={busy ? "停止" : "发送"}
              className={`w-9 h-9 rounded-full flex items-center justify-center text-white transition ${
                busy ? "bg-term-down" : "bg-term-accent hover:brightness-110"
              }`}
            >
              {busy ? <IconStop className="w-[18px] h-[18px]" /> : <IconSend className="w-[19px] h-[19px]" />}
            </button>
          </div>
        </div>
        <div className="text-center text-[11px] text-term-faint mt-2">
          Enter 发送 · Shift+Enter 换行 · 点麦克风说话再点停止转写
        </div>
      </div>
    </div>
  );
}
