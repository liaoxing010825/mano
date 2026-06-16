import { useState } from "react";
import type { ToolEvent } from "../api";

// Render a turn's tool activity as a compact, terminal-style timeline.
// Pairs each tool_call with its following tool_result; compaction shown inline.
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

function Step({ ev, result, live }: { ev: ToolEvent; result?: string; live?: string }) {
  const [open, setOpen] = useState(false);
  if (ev.type === "compaction") {
    return (
      <div className="text-xs text-term-faint num py-1">· 上下文压缩 → ~{ev.tokens} tokens</div>
    );
  }
  // tool_call (+ optional paired result). `live` is in-flight streaming stdout
  // shown before the result settles.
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

export default function ToolSteps({ events, liveOutput }: { events: ToolEvent[]; liveOutput?: string }) {
  // Pair tool_call with the immediately following tool_result for the same tool.
  const rows: { call: ToolEvent; result?: string }[] = [];
  for (let i = 0; i < events.length; i++) {
    const ev = events[i];
    if (ev.type === "tool_call") {
      const next = events[i + 1];
      if (next && next.type === "tool_result") {
        rows.push({ call: ev, result: next.result });
        i++;
      } else {
        rows.push({ call: ev });
      }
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
          result={r.result}
          live={i === lastIdx && !r.result ? liveOutput : undefined}
        />
      ))}
    </div>
  );
}
