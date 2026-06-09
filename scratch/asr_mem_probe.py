"""Probe ASR daemon memory: measure RSS at each load/optimize stage.

Run with the torch venv:
  /Users/mlamp/Projects/mano-hybrid-cua/.venv/bin/python scratch/asr_mem_probe.py

Each stage prints process RSS so we can see what actually drives the ~5.8G
resident footprint and whether a given optimization moves the resident number
(not just the on-disk size).
"""
import os
import gc
import time

MODEL_DIR = os.environ.get(
    "ASR_MODEL_DIR",
    "/Users/mlamp/Documents/models/Mano-ASR-0.8B-Instruct-1.0",
)
DEVICE = os.environ.get("ASR_DEVICE", "cpu")
LANG = os.environ.get("ASR_LANG", "中文")
# What to try: none | half | bf16 | int8 | half+int8 | bf16+int8
MODE = os.environ.get("PROBE_MODE", "none")


def rss_gb() -> float:
    """Resident set size of this process, in GB (mac/linux via ps)."""
    import subprocess
    out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(os.getpid())])
    return int(out.strip()) / 1024 / 1024  # ps gives KB on mac


def mark(label: str):
    print(f"[mem] {label:<32} RSS={rss_gb():.2f} GB", flush=True)


def count_params(model) -> tuple[int, dict]:
    """Total params + a dtype histogram (param count per dtype)."""
    import torch  # noqa
    total = 0
    by_dtype: dict = {}
    for p in model.parameters():
        n = p.numel()
        total += n
        by_dtype[str(p.dtype)] = by_dtype.get(str(p.dtype), 0) + n
    return total, by_dtype


def main():
    import torch
    mark("baseline (interpreter+torch)")

    from funasr import AutoModel
    mark("after import funasr")

    t0 = time.perf_counter()
    m = AutoModel(model=MODEL_DIR, trust_remote_code=False, device=DEVICE,
                  disable_update=True)
    mark(f"after AutoModel load ({time.perf_counter()-t0:.1f}s)")

    inner = m.model  # the actual nn.Module
    total, by_dtype = count_params(inner)
    print(f"[info] params total={total/1e9:.3f}B  by_dtype="
          f"{ {k: round(v/1e9,3) for k,v in by_dtype.items()} }", flush=True)

    # --- apply optimization in-place, then force-release replaced storage ---
    if "bf16" in MODE:
        inner.to(torch.bfloat16)
        gc.collect()
        mark("after .to(bfloat16) + gc")
    elif "half" in MODE:
        inner.half()
        gc.collect()
        mark("after .half() + gc")

    if "int8" in MODE:
        import torch.nn as nn
        # mac ARM only ships qnnpack; set it so linear_prepack has an engine.
        if "qnnpack" in torch.backends.quantized.supported_engines:
            torch.backends.quantized.engine = "qnnpack"
        # dynamic-quant Linear needs fp32 source weights; upcast first.
        inner.float()
        gc.collect()
        m.model = torch.quantization.quantize_dynamic(
            inner, {nn.Linear}, dtype=torch.qint8)
        inner = m.model
        gc.collect()
        mark("after quantize_dynamic int8 + gc")

    _, by_dtype2 = count_params(inner)
    print(f"[info] post-opt by_dtype="
          f"{ {k: round(v/1e9,3) for k,v in by_dtype2.items()} }", flush=True)

    # --- warmup + one real inference to capture activation peak ---
    warm = os.environ.get("PROBE_AUDIO") or os.path.join(MODEL_DIR, "example", "zh.mp3")
    if os.path.exists(warm):
        for i in range(int(os.environ.get("PROBE_RUNS", "1"))):
            t = time.perf_counter()
            res = m.generate(input=[warm], cache={}, batch_size=1, language=LANG, itn=True)
            dt = time.perf_counter() - t
            txt = (res[0]["text"] if res else "")[:50]
            mark(f"after inference #{i+1} ({dt:.2f}s)")
        print(f"[asr] text={txt!r}", flush=True)
        # Can the workspace be reclaimed?
        gc.collect()
        try:
            torch.cuda.empty_cache()  # no-op on cpu
        except Exception:
            pass
        if hasattr(torch, "_C") and hasattr(torch._C, "_jemalloc_release"):
            pass
        # malloc_trim on glibc; on mac this is a no-op but harmless to try
        try:
            import ctypes
            ctypes.CDLL("libc.dylib").malloc_trim  # mac has no malloc_trim
        except Exception:
            pass
        mark("after gc + empty_cache")
    else:
        print(f"[warn] no warmup audio at {warm}", flush=True)

    print(f"\n[RESULT] MODE={MODE}  final_RSS={rss_gb():.2f} GB", flush=True)


if __name__ == "__main__":
    main()
