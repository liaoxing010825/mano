import { useState } from "react";
import type { ToolEvent } from "../api";

// Render a turn's tool activity as a compact, terminal-style timeline.
// Pairs each tool_call with its following tool_result; compaction shown inline.
function shortArgs(raw?: string): { label: string; args: string } {
  // skill(...) shows as "{name}-skill(...)" with name lifted out of args.
  if (!raw) return { label: "", args: "" };
  try {
    const o = JSON.parse(raw);
    return { label: "", args: JSON.stringify(o) };
  } catch {
    return { label: "", args: raw };
  }
}

function Step({ ev, result }: { ev: ToolEvent; result?: string }) {
  const [open, setOpen] = useState(false);
  if (ev.type === "compaction") {
    return (
      <div className="text-xs text-term-faint num py-1">· 上下文压缩 → ~{ev.tokens} tokens</div>
    );
  }
  // tool_call (+ optional paired result)
  let name = ev.tool || "tool";
  let argStr = shortArgs(ev.args).args;
  if (ev.tool === "skill" && ev.args) {
    try {
      const o = JSON.parse(ev.args);
      if (o.name) {
        name = `${o.name}-skill`;
        const rest = { ...o };
        delete rest.name;
        argStr = JSON.stringify(rest);
      }
    } catch {
      /* keep */
    }
  }
  const isErr = result?.startsWith("Error") || result?.startsWith("REJECT") || result?.startsWith("MISS");
  return (
    <div className="border-l-2 border-term-border pl-3 py-0.5">
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex items-start gap-2 text-left text-[13px] font-mono w-full hover:text-term-text text-term-muted"
      >
        <span className={result ? (isErr ? "text-term-down" : "text-term-up") : "text-term-warn"}>●</span>
        <span>
          <span className="text-term-accent">{name}</span>
          <span className="text-term-faint">({argStr.slice(0, 110)})</span>
        </span>
      </button>
      {open && result && (
        <pre className="mt-1 bg-term-panel2 rounded p-2 text-[12px] text-term-muted overflow-x-auto max-h-64 whitespace-pre-wrap">
          {result.slice(0, 4000)}
        </pre>
      )}
    </div>
  );
}

export default function ToolSteps({ events }: { events: ToolEvent[] }) {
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
  if (rows.length === 0) return null;
  return (
    <div className="my-2 space-y-0.5">
      {rows.map((r, i) => (
        <Step key={i} ev={r.call} result={r.result} />
      ))}
    </div>
  );
}
