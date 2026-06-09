"""Locate who holds the ~3.5G of live tensors after inference.

Run with the torch venv:
  /Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python scratch/asr_holder_probe.py

Strategy: after one generate(), walk all live torch tensors, keep the big ones,
and for each ask gc.get_referrers() to find what object holds it. Classify the
holder (module attr? dict cache? local in a frame?). That tells us whether a
post-inference release is a few-line daemon fix or a funasr-internals problem.
"""
import os
import gc
import subprocess

MODEL_DIR = os.environ.get(
    "ASR_MODEL_DIR",
    "/Users/mlamp/Documents/models/Mano-ASR-0.8B-Instruct-1.0",
)
DEVICE = os.environ.get("ASR_DEVICE", "cpu")
LANG = os.environ.get("ASR_LANG", "中文")
AUDIO = os.environ.get("PROBE_AUDIO",
                       os.path.join(MODEL_DIR, "example", "zh.mp3"))


def rss():
    out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])
    return int(out.strip()) / 1024 / 1024


def big_tensors(min_mb=20):
    import torch
    out = []
    for o in gc.get_objects():
        try:
            if isinstance(o, torch.Tensor):
                mb = o.numel() * o.element_size() / 1e6
                if mb >= min_mb:
                    out.append((mb, o))
        except Exception:
            pass
    out.sort(key=lambda x: -x[0])
    return out


def describe_holder(t):
    """Best-effort: what holds this tensor?"""
    import torch
    refs = gc.get_referrers(t)
    notes = []
    for r in refs:
        if isinstance(r, dict):
            # find the key under which t is stored
            keys = [k for k, v in r.items() if v is t]
            # is this dict a module's __dict__ / _buffers / a cache?
            owners = gc.get_referrers(r)
            owner_types = []
            for ow in owners:
                if isinstance(ow, torch.nn.Module):
                    owner_types.append(f"nn.Module<{type(ow).__name__}>")
                else:
                    owner_types.append(type(ow).__name__)
            notes.append(f"dict keys={keys[:3]} owned_by={owner_types[:3]}")
        elif isinstance(r, (list, tuple)):
            notes.append(f"{type(r).__name__}[len={len(r)}]")
        elif isinstance(r, torch.nn.Module):
            notes.append(f"direct-attr-of nn.Module<{type(r).__name__}>")
        else:
            notes.append(type(r).__name__)
    return notes[:5]


def main():
    import torch
    from funasr import AutoModel
    print(f"[mem] start RSS={rss():.2f}G", flush=True)
    m = AutoModel(model=MODEL_DIR, trust_remote_code=False, device=DEVICE,
                  disable_update=True)
    print(f"[mem] after load RSS={rss():.2f}G", flush=True)

    res = m.generate(input=[AUDIO], cache={}, batch_size=1, language=LANG, itn=True)
    print(f"[mem] after infer RSS={rss():.2f}G  text={res[0]['text'][:30]!r}", flush=True)

    bt = big_tensors()
    total = sum(mb for mb, _ in bt) / 1000
    print(f"\n[live] {len(bt)} tensors >=20MB, total={total:.2f}G", flush=True)
    for mb, t in bt[:15]:
        holders = describe_holder(t)
        print(f"  {mb:7.1f}MB shape={tuple(t.shape)} dtype={t.dtype} "
              f"grad={t.requires_grad}\n           held_by={holders}", flush=True)

    # Is m.model.* holding any of them? scan module attributes for big tensors.
    print("\n[scan] big tensors reachable as direct module attributes:", flush=True)
    seen = 0
    for name, mod in m.model.named_modules():
        for attr, val in vars(mod).items():
            if isinstance(val, torch.Tensor) and val.numel() * val.element_size() > 20e6:
                if not isinstance(val, torch.nn.Parameter):
                    print(f"  {name}.{attr}: {tuple(val.shape)} "
                          f"{val.numel()*val.element_size()/1e6:.0f}MB", flush=True)
                    seen += 1
    if not seen:
        print("  (none — not stored as plain module attributes)", flush=True)

    # Try the obvious release: drop result refs, clear caches, gc.
    del res
    gc.collect()
    print(f"\n[mem] after del res + gc RSS={rss():.2f}G", flush=True)


if __name__ == "__main__":
    main()
