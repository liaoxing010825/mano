"""kronos skill - one-shot setup: deps + weights + smoke test.

Run once after cloning so `QUANT_MODE=kronos` works:

    python skills/kronos/scripts/setup.py

It is idempotent (safe to re-run): already-installed deps and already-downloaded
weights are skipped. Steps:

  A. Check torch is importable in THIS interpreter (config.KRONOS_PYTHON, which
     defaults to sys.executable). torch is NOT auto-installed - it is large and
     platform-specific; the script tells you how if it is missing.
  B. pip install Kronos's light deps (einops/huggingface_hub/safetensors/pandas/
     tqdm/matplotlib), read from KRONOS_DIR/requirements.txt. torch is skipped.
  C. snapshot_download the weights (NeoQuasar/Kronos-Tokenizer-base + Kronos-small,
     MIT) into config.KRONOS_TOKENIZER_DIR / KRONOS_MODEL_DIR.
  D. Smoke test: `from model import Kronos, KronosTokenizer` against KRONOS_DIR.

Paths come from config.py (KRONOS_DIR/_local_models/...), so this and the runner
always agree on where weights live.
"""
import os
import subprocess
import sys

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
# scripts -> kronos -> skills -> repo root, so `import config` works from any cwd.
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_SCRIPT_DIR)))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

import config  # noqa: E402

# (HF repo id, local target dir) - from Kronos README model table (NeoQuasar org).
_WEIGHTS = [
    ("NeoQuasar/Kronos-Tokenizer-base", config.KRONOS_TOKENIZER_DIR),
    ("NeoQuasar/Kronos-small", config.KRONOS_MODEL_DIR),
]

# Kronos's own deps minus torch (handled separately in step A - too big/platform-
# specific to auto-install). Kept in sync with KRONOS_DIR/requirements.txt.
_PIP_DEPS = [
    "numpy", "pandas", "einops", "huggingface_hub", "safetensors", "tqdm", "matplotlib",
]


def _ok(msg):
    print(f"  [OK] {msg}")


def _warn(msg):
    print(f"  [!] {msg}")


def step_a_check_torch() -> bool:
    print("[A] checking torch in", config.KRONOS_PYTHON)
    try:
        import torch  # noqa: F401
        _ok(f"torch {torch.__version__}")
        return True
    except ImportError:
        _warn("torch NOT found in this interpreter. Install it first, e.g.:\n"
              f"      {config.KRONOS_PYTHON} -m pip install torch\n"
              "    (CPU wheel is fine - Kronos runs on CPU here.) Then re-run setup.")
        return False


def step_b_pip_deps() -> None:
    print("[B] installing light deps:", ", ".join(_PIP_DEPS))
    rc = subprocess.run(
        [config.KRONOS_PYTHON, "-m", "pip", "install", "-q", *_PIP_DEPS]
    ).returncode
    if rc == 0:
        _ok("deps installed/up-to-date")
    else:
        _warn(f"pip exited {rc}; check output above")


def step_c_download_weights() -> None:
    print("[C] downloading weights ->", os.path.join(config.KRONOS_DIR, "_local_models"))
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        _warn("huggingface_hub missing (step B may have failed); skipping download")
        return
    for repo_id, dest in _WEIGHTS:
        name = os.path.basename(dest)
        # Treat a dir with a config.json as already present (snapshot complete).
        if os.path.isfile(os.path.join(dest, "config.json")):
            _ok(f"{name} already present")
            continue
        print(f"    fetching {repo_id} ...")
        try:
            snapshot_download(repo_id=repo_id, local_dir=dest)
            _ok(f"{name} downloaded")
        except Exception as e:  # noqa: BLE001
            _warn(f"{name} download failed: {type(e).__name__}: {e}")


def step_d_smoke_test() -> bool:
    print("[D] smoke test: import model from", config.KRONOS_DIR)
    if config.KRONOS_DIR not in sys.path:
        sys.path.insert(0, config.KRONOS_DIR)
    try:
        from model import Kronos, KronosTokenizer  # noqa: F401
        _ok("from model import Kronos, KronosTokenizer")
    except Exception as e:  # noqa: BLE001
        _warn(f"cannot import Kronos model: {type(e).__name__}: {e}")
        return False
    missing = [os.path.basename(d) for _, d in _WEIGHTS
               if not os.path.isfile(os.path.join(d, "config.json"))]
    if missing:
        _warn("weights still missing: " + ", ".join(missing))
        return False
    _ok("weights present")
    return True


def main() -> None:
    print("=== kronos skill setup ===")
    print("KRONOS_DIR   :", config.KRONOS_DIR)
    print("KRONOS_PYTHON:", config.KRONOS_PYTHON)
    print("DEVICE       :", config.KRONOS_DEVICE)
    print()

    has_torch = step_a_check_torch()
    step_b_pip_deps()
    step_c_download_weights()
    ok = step_d_smoke_test()

    print()
    if has_torch and ok:
        print("[OK] setup complete. Try:\n"
              "   set QUANT_MODE=kronos   (PowerShell: $env:QUANT_MODE='kronos')\n"
              "   python skills/kronos/scripts/predict.py predict "
              "--code 600519.SH --path processed/600519_SH_daily_kronos.csv")
        sys.exit(0)
    print("[!] setup incomplete - see warnings above.")
    sys.exit(1)


if __name__ == "__main__":
    main()
