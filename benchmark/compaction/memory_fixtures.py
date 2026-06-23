"""Isolated memory directory for the cross-session memory dimension (dimension 4).

memory.py binds _MEM_DIR / USER_FILE from MANO_ALTO_MEMORY at IMPORT time, so to
point memory at a throwaway directory we must (a) set the env var, then (b)
reload memory so the module-level paths re-evaluate, and (c) reload agent so
Conversation.__init__'s `import memory` picks up the reloaded module. We restore
and reload back on exit so no later dimension sees the throwaway dir — and we
NEVER touch the real ~/.mano-alto/memory.
"""
from __future__ import annotations

import importlib
import os
import shutil
import sys
import tempfile
from contextlib import contextmanager

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.normpath(os.path.join(_HERE, "..", ".."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)


@contextmanager
def isolated_memory(profile: dict | None):
    """Run the body with memory backed by a fresh temp dir seeded from `profile`.

    profile=None  -> save_onboarding(None): marks bootstrap, writes no user.md
                     (the 'skipped onboarding' path — memory_block() is empty).
    profile=dict  -> write_user(build_user_memory(profile)): the persona is
                     injected into the next Conversation's system prompt.

    Yields (tmp_dir, memory_module, agent_module) — both modules are the freshly
    reloaded ones the caller must use (the caller's earlier `import agent` refers
    to the pre-reload object). On exit: restore env, reload both modules back to
    the original directory, and delete the temp dir.
    """
    tmp = tempfile.mkdtemp(prefix="manoalto-bench-mem-")
    old_env = os.environ.get("MANO_ALTO_MEMORY")
    os.environ["MANO_ALTO_MEMORY"] = tmp

    import memory
    importlib.reload(memory)              # _MEM_DIR/USER_FILE re-evaluate to tmp
    assert memory.USER_FILE.startswith(tmp), \
        f"isolation failed: USER_FILE={memory.USER_FILE} not under {tmp}"

    import agent
    importlib.reload(agent)               # Conversation.__init__ -> import memory (reloaded)

    try:
        memory.save_onboarding(profile)
        yield tmp, memory, agent
    finally:
        if old_env is None:
            os.environ.pop("MANO_ALTO_MEMORY", None)
        else:
            os.environ["MANO_ALTO_MEMORY"] = old_env
        importlib.reload(memory)
        importlib.reload(agent)
        shutil.rmtree(tmp, ignore_errors=True)


# ========== smoke / isolation self-test ==========

def _selftest() -> int:
    os.environ.setdefault("ANTHROPIC_API_KEY", "sk-placeholder-pure-test")
    failures = 0

    def expect(cond, label):
        nonlocal failures
        if not cond:
            failures += 1
        print(f"  [{'ok' if cond else 'FAIL'}] {label}")

    real_dir = os.path.join(os.path.expanduser("~"), ".mano-alto", "memory")

    # profile dict -> memory_block contains the persona, real dir untouched
    prof = {"about_user": "只看白酒板块的基金经理", "preferences": "金额用亿元"}
    with isolated_memory(prof) as (tmp, mem, _ag):
        block = mem.memory_block()
        expect("基金经理" in block, f"persona injected into memory_block")
        expect(tmp != real_dir and mem.USER_FILE.startswith(tmp),
               "memory points at temp dir, not real ~/.mano-alto/memory")
        expect(os.path.isfile(os.path.join(tmp, "user.md")), "user.md written in temp")

    # after exit, memory reloaded back; env restored
    import memory
    expect(not memory.USER_FILE.startswith(tmp), "memory restored after exit")

    # profile None -> empty memory_block, no user.md
    with isolated_memory(None) as (tmp2, mem2, _ag2):
        expect(mem2.memory_block() == "", "skip profile -> empty memory_block")
        expect(not os.path.isfile(os.path.join(tmp2, "user.md")),
               "skip profile -> no user.md")

    # temp dirs cleaned up
    expect(not os.path.isdir(tmp), "first temp dir removed")
    expect(not os.path.isdir(tmp2), "second temp dir removed")

    print(f"\n{'all passed' if failures == 0 else str(failures) + ' FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(_selftest())
