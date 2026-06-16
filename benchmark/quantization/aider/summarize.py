# -*- coding: utf-8 -*-
"""summarize.py — aider polyglot raw 结果 → 入库汇总 JSON(对齐 tau3 summarize)。

aider 跑批产物是每题一个 .aider.results.json(raw,不入库)。本脚本按语言聚合成
小汇总 JSON,落 ../../results/quantization/aider/<ts>_<lang>_<backend>.json。

用法:
  python summarize.py <run_dir> --lang cpp --backend local --out <汇总.json>
  # run_dir 是 aider tmp.benchmarks/ 下的某个 dated 运行目录
"""
import json, glob, os, argparse, datetime

def stat(run_dir, lang):
    fs = glob.glob(os.path.join(run_dir, lang, 'exercises', 'practice', '*', '.aider.results.json'))
    done = p1 = p2 = exc = 0
    for f in fs:
        try: d = json.load(open(f, encoding='utf-8'))
        except: continue
        if len(d) == 1:           # 只有 {"exception":...} = 环境异常,不计
            exc += 1; continue
        done += 1
        o = d.get('tests_outcomes') or []
        if o and o[0]: p1 += 1    # 首次尝试通过
        if any(o):     p2 += 1    # 含重试通过(主指标)
    return done, p1, p2, exc

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('run_dir')
    ap.add_argument('--lang', required=True)
    ap.add_argument('--backend', default='local', choices=['local', 'cloud'])
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    done, p1, p2, exc = stat(a.run_dir, a.lang)
    obj = {
        "benchmark": "quantization", "suite": "aider-polyglot",
        "timestamp": datetime.datetime.now().isoformat(timespec='seconds'),
        "backend": a.backend, "language": a.lang,
        "edit_format": "diff", "tries": 2,
        "total": done, "pass1_count": p1, "pass2_count": p2,
        "pass_rate_1": round(p1 / done, 4) if done else 0,
        "pass_rate_2": round(p2 / done, 4) if done else 0,
        "exceptions": exc,
    }
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump(obj, open(a.out, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
    print(f"{a.lang} {a.backend}: pass2={p2}/{done} -> {a.out}")
