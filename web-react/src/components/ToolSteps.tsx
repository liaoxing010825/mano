import { useState } from "react";
import { postShellApprove, type ToolEvent } from "../api";

// Render a turn's tool activity as a compact, terminal-style timeline.
// Pairs each tool_call with its following tool_result; compaction shown inline;
// approval_request renders an inline 3-button card while the tool is blocked
// waiting for the user's verdict.

function shortArgs(raw?: string): { label: string; args: string } {
  // Compact the JSON args onto one line; fall back to the raw string.
  if (!raw) return { label: "", args: "" };
  try {
    const o = JSON.parse(raw);
    return { label: "", args: JSON.stringify(o) };
  } catch {
    return { label: "", args: raw };
  }
}

function ApprovalCard({
  ev, sessionId, settled,
}: { ev: ToolEvent; sessionId: string | null; settled: boolean }) {
  // `settled` is true once the corresponding tool_result has arrived — the
  // tool already moved on, so the card flips to a passive "decision was X"
  // line and disables the buttons.
  const [pending, setPending] = useState<null | "allow_once" | "allow_remember" | "deny">(null);
  const [chosen, setChosen] = useState<null | "allow_once" | "allow_remember" | "deny">(null);
  const argv0 = ev.suggested_prefix?.argv0 || "<cmd>";
  const prefix = ev.suggested_prefix?.path_prefix || "";
  const rememberLabel = prefix ? `允许并记住 (${argv0} 在 ${prefix})` : `允许并记住 (${argv0})`;
  const disabled = settled || pending !== null || chosen !== null || !sessionId;

  async function decide(decision: "allow_once" | "allow_remember" | "deny") {
    if (disabled) return;
    setPending(decision);
    try {
      if (sessionId && ev.approval_id) {
        await postShellApprove(sessionId, ev.approval_id, decision);
      }
      setChosen(decision);
    } catch {
      // Failure → reset so user can retry; the underlying tool still waits
      // (timeout=300s) so a quick retry is fine.
      setPending(null);
    }
  }

  const decisionLabel = (d: typeof chosen) =>
    d === "allow_once" ? "已允许（仅本次）"
    : d === "allow_remember" ? "已允许并记住"
    : d === "deny" ? "已拒绝"
    : "";

  return (
    <div className="ml-3 mt-1 mb-1 border border-term-warn/40 bg-term-warn/5 rounded-md px-3 py-2 font-mono text-[12.5px]">
      <div className="text-term-warn font-semibold mb-1">⚠ 需要授权</div>
      <div className="text-term-text mb-0.5">
        <span className="text-term-faint">命令: </span>
        <code className="text-term-accent">{ev.command}</code>
      </div>
      <div className="text-term-muted mb-2">
        <span className="text-term-faint">原因: </span>{ev.reason}
      </div>
      {chosen ? (
        <div className="text-[12px] text-term-muted">
          {decisionLabel(chosen)}
        </div>
      ) : settled ? (
        <div className="text-[12px] text-term-faint">已超时或被取消</div>
      ) : (
        <div className="flex flex-wrap gap-2">
          <button
            disabled={disabled}
            onClick={() => decide("allow_once")}
            className="h-7 px-3 rounded text-[12px] bg-term-accent/15 text-term-accent border border-term-accent/40 hover:bg-term-accent/25 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            允许一次
          </button>
          <button
            disabled={disabled}
            onClick={() => decide("allow_remember")}
            className="h-7 px-3 rounded text-[12px] bg-term-up/15 text-term-up border border-term-up/40 hover:bg-term-up/25 disabled:opacity-50 disabled:cursor-not-allowed"
            title={`将向 ~/.mano-alto/shell_permissions.json 追加规则`}
          >
            {rememberLabel}
          </button>
          <button
            disabled={disabled}
            onClick={() => decide("deny")}
            className="h-7 px-3 rounded text-[12px] bg-term-down/15 text-term-down border border-term-down/40 hover:bg-term-down/25 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            拒绝
          </button>
        </div>
      )}
    </div>
  );
}

function Step({
  ev, approval, result, live, sessionId,
}: {
  ev: ToolEvent;
  approval?: ToolEvent;
  result?: string;
  live?: string;
  sessionId: string | null;
}) {
  const [open, setOpen] = useState(false);
  if (ev.type === "compaction") {
    return (
      <div className="text-xs text-term-faint num py-1">· 上下文压缩 → ~{ev.tokens} tokens</div>
    );
  }
  // tool_call (+ optional paired result + optional inline approval card).
  // `live` is in-flight streaming stdout shown before the result settles.
  const name = ev.tool || "tool";
  const argStr = shortArgs(ev.args).args;
  const isErr = result?.startsWith("Error") || result?.startsWith("REJECT") || result?.startsWith("MISS");
  const streaming = !result && !!live;
  return (
    <div className="border-l-2 border-term-border pl-3 py-0.5">
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex items-start gap-2 text-left text-[13px] font-mono w-full hover:text-term-text text-term-muted"
      >
        <span className={result ? (isErr ? "text-term-down" : "text-term-up") : "text-term-warn"}>
          {streaming ? "◍" : "●"}
        </span>
        <span>
          <span className="text-term-accent">{name}</span>
          <span className="text-term-faint">({argStr.slice(0, 110)})</span>
        </span>
      </button>
      {/* approval card: visible while waiting, downgrades to "decision was X" once a tool_result lands */}
      {approval && (
        <ApprovalCard ev={approval} sessionId={sessionId} settled={!!result} />
      )}
      {/* live streaming stdout while the tool runs (auto-shown, no toggle) */}
      {streaming && (
        <pre className="mt-1 bg-term-panel2 rounded p-2 text-[12px] text-term-muted overflow-x-auto max-h-64 whitespace-pre-wrap">
          {live!.slice(-4000)}
          <span className="cursor-blink">▌</span>
        </pre>
      )}
      {open && result && (
        <pre className="mt-1 bg-term-panel2 rounded p-2 text-[12px] text-term-muted overflow-x-auto max-h-64 whitespace-pre-wrap">
          {result.slice(0, 4000)}
        </pre>
      )}
    </div>
  );
}

export default function ToolSteps({
  events, liveOutput, sessionId,
}: { events: ToolEvent[]; liveOutput?: string; sessionId: string | null }) {
  // Walk events: each tool_call consumes any subsequent approval_request +
  // tool_result that belong to the same logical step (until the next tool_call
  // or end of list). Compaction stays inline.
  const rows: { call: ToolEvent; approval?: ToolEvent; result?: string }[] = [];
  for (let i = 0; i < events.length; i++) {
    const ev = events[i];
    if (ev.type === "tool_call") {
      let approval: ToolEvent | undefined;
      let result: string | undefined;
      let j = i + 1;
      while (j < events.length && events[j].type !== "tool_call") {
        const cur = events[j];
        if (cur.type === "approval_request") approval = cur;
        else if (cur.type === "tool_result") { result = cur.result; j++; break; }
        j++;
      }
      rows.push({ call: ev, approval, result });
      i = j - 1;  // -1 because the for-loop will i++; we point at the last consumed
    } else if (ev.type === "compaction") {
      rows.push({ call: ev });
    }
  }
  if (rows.length === 0 && !liveOutput) return null;
  // The last row is "in flight" iff it has no result yet — that's where live
  // streaming stdout belongs.
  const lastIdx = rows.length - 1;
  return (
    <div className="my-2 space-y-0.5">
      {rows.map((r, i) => (
        <Step
          key={i}
          ev={r.call}
          approval={r.approval}
          result={r.result}
          live={i === lastIdx && !r.result ? liveOutput : undefined}
          sessionId={sessionId}
        />
      ))}
    </div>
  );
}
