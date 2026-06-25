"""Score ASR financial hotword recognition: baseline vs hotword-injected.

Loads the Mano-ASR model once, transcribes each synthesized clip twice (no
hotwords / with hotwords), and reports per-term hit rates for the hard finance
terms embedded in each reference. Run via tests/asr_hotword_test.sh (which
synthesizes the audio first), or standalone with --workdir pointing at *.wav
plus a sibling spec.

Hotwords = all stock names from securities.csv + a small finance jargon list,
which is exactly what the production path (OPEN_QUESTIONS #1) plans to inject.
"""
import argparse
import contextlib
import csv
import io
import os

import torch
from funasr import AutoModel

MODEL_DIR = os.environ.get(
    "ASR_MODEL_DIR", "/Users/mlamp/Documents/models/Mano-ASR-0.8B-Instruct-1.0")
LLM_DTYPE = os.environ.get("ASR_LLM_DTYPE", "bf16")

# (clip id, reference text, [target terms to score]). Keep in sync with the
# sentences synthesized in asr_hotword_test.sh.
CLIPS = [
    ("c1", "今天重点看涪陵榨菜和中炬高新，海天味业估值偏高，调味品板块整体承压。",
     ["涪陵榨菜", "中炬高新", "海天味业", "调味品", "估值"]),
    ("c2", "莎普爱思和海正药业都上了龙虎榜，惠城环保融资融券余额大增。",
     ["莎普爱思", "海正药业", "龙虎榜", "惠城环保", "融资融券"]),
    ("c3", "古井贡酒和山西汾酒走势分化，泸州老窖跟跌，北向资金净流入但一致预期下修。",
     ["古井贡酒", "山西汾酒", "泸州老窖", "北向资金", "一致预期"]),
    ("c4", "康冠科技业绩超预期，市盈率分位回到历史低位，机构上调目标价。",
     ["康冠科技", "市盈率", "分位", "目标价"]),
]

# Finance jargon to add on top of the stock names. Names come from securities.csv.
JARGON = ["北向资金", "一致预期", "目标价", "市盈率", "市净率", "分位", "龙虎榜",
          "融资融券", "估值", "调味品", "白酒", "净流入", "下修", "上调",
          "超预期", "建仓", "减持", "股息率", "商誉减值", "可转债"]


def load_hotwords(securities_csv: str) -> list:
    names = []
    if os.path.exists(securities_csv):
        with open(securities_csv, encoding="utf-8") as f:
            for row in csv.DictReader(f):
                n = (row.get("name") or "").strip()
                if n:
                    names.append(n)
    # Dedup, keep order; names first (highest relevance), then jargon.
    seen, out = set(), []
    for w in names + JARGON:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True, help="dir holding c1.wav ... c4.wav")
    # securities.csv lives in the agent workspace (MANO_ALTO_DATA), not the repo.
    _default_sec = os.path.join(
        os.environ.get("MANO_ALTO_DATA")
        or os.path.join(os.path.expanduser("~"), ".mano-alto", "workspace"),
        "wind", "securities.csv",
    )
    ap.add_argument("--securities", default=_default_sec)
    args = ap.parse_args()

    hotwords = load_hotwords(args.securities)
    print(f"[info] {len(hotwords)} hotwords (stock names + jargon); dtype={LLM_DTYPE}")
    print(f"[info] loading model ...", flush=True)
    m = AutoModel(model=MODEL_DIR, trust_remote_code=False, device="cpu",
                  disable_update=True)
    dt_kw = {} if LLM_DTYPE == "fp32" else {"llm_dtype": LLM_DTYPE}

    def gen(path, hw):
        kw = dict(dt_kw)
        if hw:
            kw["hotwords"] = hotwords
        with contextlib.redirect_stderr(io.StringIO()), torch.inference_mode():
            r = m.generate(input=[path], cache={}, batch_size=1,
                           language="中文", itn=True, **kw)
        return r[0]["text"]

    tot = {"base": [0, 0], "hot": [0, 0]}  # [hits, total]
    rows = []
    for cid, ref, terms in CLIPS:
        wav = os.path.join(args.workdir, f"{cid}.wav")
        if not os.path.exists(wav):
            print(f"[skip] {wav} missing")
            continue
        base = gen(wav, hw=False)
        hot = gen(wav, hw=True)
        b_hits = [t for t in terms if t in base]
        h_hits = [t for t in terms if t in hot]
        tot["base"][0] += len(b_hits); tot["base"][1] += len(terms)
        tot["hot"][0] += len(h_hits); tot["hot"][1] += len(terms)
        rows.append((cid, ref, terms, base, hot, b_hits, h_hits))

    print("\n" + "=" * 78)
    for cid, ref, terms, base, hot, b_hits, h_hits in rows:
        print(f"\n[{cid}] REF : {ref}")
        print(f"     BASE: {base}")
        print(f"     HOT : {hot}")
        miss_b = [t for t in terms if t not in b_hits]
        miss_h = [t for t in terms if t not in h_hits]
        print(f"     terms={len(terms)}  base {len(b_hits)}/{len(terms)} "
              f"(miss: {miss_b or '-'})  hot {len(h_hits)}/{len(terms)} "
              f"(miss: {miss_h or '-'})")

    print("\n" + "=" * 78)
    bh, bt = tot["base"]; hh, ht = tot["hot"]
    print(f"TOTAL term hit-rate:")
    print(f"  no hotwords : {bh}/{bt} = {100*bh/bt:.0f}%")
    print(f"  hotwords    : {hh}/{ht} = {100*hh/ht:.0f}%")
    delta = (hh - bh)
    print(f"  delta       : {'+' if delta>=0 else ''}{delta} terms "
          f"({100*(hh-bh)/bt:+.0f} pts)")


if __name__ == "__main__":
    main()
