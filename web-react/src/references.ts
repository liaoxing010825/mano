// Derive the data-source references for a turn from its tool events.
//
// The agent is file-driven: wind writes data to files and reports their paths
// in tool results (e.g. "OK 600519.SH ... ready: wind/market/600519_SH_daily.csv
// (...)"), and shell reads those paths. So the files a report is grounded in are
// already present in the event stream — no agent change needed. We harvest those
// relative paths and show them under the answer as clickable citations.

import type { ToolEvent } from "./api";

export interface Reference {
  path: string;
  label: string; // human category, derived from the path
}

// Relative data-workspace paths the agent emits. Anchored to known top dirs so
// we don't pick up unrelated tokens.
const PATH_RE = /\b(?:wind|processed|output|memory)\/[\w./-]+\.(?:csv|json|txt)\b/g;

// Map a path to a short Chinese category label by its directory segments.
function labelFor(path: string): string {
  const seg = path.split("/");
  const top = seg[0];
  const sub = seg.length > 2 ? seg[1] : "";
  const map: Record<string, string> = {
    market: "行情",
    intraday: "盘中",
    realtime: "实时快照",
    index: "指数",
    moneyflow: "资金流",
    financials: "财务",
    dividends: "分红",
    valuation: "估值",
    reports: "研报",
    consensus: "一致预期",
  };
  if (top === "wind") {
    if (sub && map[sub]) return map[sub];
    if (path.endsWith("securities.csv")) return "证券主表";
    if (path.endsWith("fundamentals.json")) return "基本面";
    return "Wind 数据";
  }
  if (top === "processed") return "量化输入";
  if (top === "output") return "报告产物";
  if (top === "memory") return "记忆";
  return "数据";
}

// Extract de-duplicated references from a turn's events, preserving first-seen
// order. Sources: every tool_result text (wind OK lines are authoritative) and
// shell tool_call args (paths the model chose to read).
export function extractReferences(events: ToolEvent[]): Reference[] {
  const seen = new Set<string>();
  const out: Reference[] = [];
  const scan = (text?: string) => {
    if (!text) return;
    const matches = text.match(PATH_RE);
    if (!matches) return;
    for (const m of matches) {
      if (!seen.has(m)) {
        seen.add(m);
        out.push({ path: m, label: labelFor(m) });
      }
    }
  };
  for (const ev of events) {
    if (ev.type === "tool_result") scan(ev.result);
    else if (ev.type === "tool_call") scan(ev.args);
  }
  return out;
}
