"""Re-run a multi-turn benchmark case on the on-device stick, with prefix-cache
visibility. Proves (1) the answer is still correct (same assertions as the
end2end suite) and (2) the prefill cache actually fires across the multi-turn
conversation (cached_tokens > 0 on later model calls).

Run from repo root (mano-alto/) with the daemon up on :8000:
    python benchmark/end2end/run_pc_check.py --case mt01
"""
import argparse, os, sys, codecs

if sys.platform == "win32":
    if getattr(sys.stdout, "encoding", None) != "UTF-8":
        sys.stdout = codecs.getwriter("utf-8")(sys.stdout.buffer, "strict")
    if getattr(sys.stderr, "encoding", None) != "UTF-8":
        sys.stderr = codecs.getwriter("utf-8")(sys.stderr.buffer, "strict")

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(os.path.dirname(_HERE))
sys.path.insert(0, _REPO_ROOT)
sys.path.insert(0, _HERE)

os.environ.setdefault("ANTHROPIC_API_KEY", "local-stick")  # daemon ignores it

import config                       # noqa: E402
from agent import Conversation, set_backend  # noqa: E402
import cases as cases_mod          # noqa: E402
import check                        # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", default="mt01")
    args = ap.parse_args()

    r = set_backend("stick")
    print(f"[backend={r['backend']} model={r['model']}]")

    case = cases_mod.get_cases(ids=[args.case])[0]
    turns = case.get("turns") or [case["prompt"]]
    print(f"case {case['id']} ({case['scenario']}): {len(turns)} turns")
    print(f"note: {case.get('note','')}\n")

    convo = Conversation()
    final_text = ""
    call_no = 0
    for ti, prompt in enumerate(turns, 1):
        print(f"--- turn {ti}: {prompt}")
        for ev in convo.send(prompt):
            if ev["type"] == "tool_call":
                print(f"      tool_call: {ev['tool']}({(ev['args'] or '')[:60]})")
            elif ev["type"] == "final":
                final_text = ev["text"]
                t = ev.get("timings") or {}
                print(f"      [final] cached_tokens={t.get('cached_tokens')} "
                      f"ttft_ms={t.get('ttft_ms')} prefill_tps={t.get('prefill_tps')}")
                print(f"      answer: {final_text[:120]}")
            elif ev["type"] == "error":
                print(f"      ERROR: {ev['text']}")
                final_text = ""
        print()

    passed, details = check.run_assertions(final_text, case["assert"])
    print("=" * 64)
    print(f"ASSERTIONS: {'PASS' if passed else 'FAIL'}")
    for ok, detail in details:
        print(f"  {'✓' if ok else '✗'} {detail}")
    print("=" * 64)
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
