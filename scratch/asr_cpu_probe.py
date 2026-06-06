"""ASR speed probe: warm + repeated runs to get a stable RTF (real-time factor).

RTF = inference_time / audio_duration. <1 means faster than real time.
First run includes warmup/compile; we report warm runs separately.
"""
import os
import time

MODEL_DIR = "/Users/mlamp/Documents/models/Mano-ASR-0.8B-Instruct-1.0"
DEVICE = os.environ.get("ASR_DEVICE", "cpu")
AUDIO = [("zh", 5.616), ("en", 7.176), ("ja", 7.224)]

from funasr import AutoModel

t0 = time.perf_counter()
model = AutoModel(model=MODEL_DIR, trust_remote_code=False, device=DEVICE, disable_update=True)
print(f"[load] {DEVICE} in {time.perf_counter()-t0:.1f}s\n")


def run(tag, dur):
    wav = f"{MODEL_DIR}/example/{tag}.mp3"
    t = time.perf_counter()
    res = model.generate(input=[wav], cache={}, batch_size=1, language="中文", itn=True)
    el = time.perf_counter() - t
    txt = (res[0]["text"] if res else "")[:40]
    print(f"  {tag} ({dur}s audio): {el:.1f}s  RTF={el/dur:.2f}   {txt}")
    return el / dur


print("== warmup (zh x1, discarded) ==")
run("zh", 5.616)
print("\n== timed runs ==")
rtfs = []
for tag, dur in AUDIO:
    rtfs.append(run(tag, dur))
print(f"\n[summary] device={DEVICE}  mean RTF={sum(rtfs)/len(rtfs):.2f} "
      f"(>1 = slower than real time)")
