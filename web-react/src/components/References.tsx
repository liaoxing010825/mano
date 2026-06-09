import { useState } from "react";
import { fetchFile, type FileContent } from "../api";
import type { Reference } from "../references";

// "数据来源" panel under an answer: lists the data files the agent read for this
// turn (harvested from tool events), each clickable to preview its content.
// Terminal dark style, matching ToolSteps.

function RefChip({ refr }: { refr: Reference }) {
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<FileContent | null>(null);
  const [err, setErr] = useState<string>("");
  const [loading, setLoading] = useState(false);

  async function toggle() {
    const next = !open;
    setOpen(next);
    if (next && !data && !err) {
      setLoading(true);
      const res = await fetchFile(refr.path);
      setLoading(false);
      if ("error" in res) setErr(res.error);
      else setData(res);
    }
  }

  return (
    <div>
      <button
        onClick={toggle}
        className="flex items-center gap-1.5 text-left text-[12px] font-mono text-term-muted hover:text-term-accent transition-colors"
        title={refr.path}
      >
        <span className="text-term-faint">{open ? "▾" : "▸"}</span>
        <span className="text-term-accent">{refr.label}</span>
        <span className="text-term-faint truncate max-w-[260px]">{refr.path}</span>
      </button>
      {open && (
        <pre className="mt-1 mb-1.5 ml-4 bg-term-panel2 rounded p-2 text-[11px] text-term-muted overflow-x-auto max-h-64 whitespace-pre-wrap">
          {loading ? "读取中…" : err ? `[读取失败] ${err}` : data?.content}
          {data?.truncated && "\n[… 已截断]"}
        </pre>
      )}
    </div>
  );
}

export default function References({ refs }: { refs: Reference[] }) {
  const [show, setShow] = useState(false);
  if (refs.length === 0) return null;
  return (
    <div className="mt-2 border-t border-term-border/50 pt-1.5">
      <button
        onClick={() => setShow((v) => !v)}
        className="flex items-center gap-1.5 text-[11px] text-term-faint hover:text-term-muted num"
      >
        <span>{show ? "▾" : "▸"}</span>
        <span>数据来源 · {refs.length}</span>
      </button>
      {show && (
        <div className="mt-1.5 space-y-0.5">
          {refs.map((r) => (
            <RefChip key={r.path} refr={r} />
          ))}
        </div>
      )}
    </div>
  );
}
