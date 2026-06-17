"""Aggregate every cases/*.py CASES list into one ALL_CASES table.

Adding a new dimension is one new file plus one import line below — runner
discovers cases purely through this module.
"""
from .codegen import CASES as CODEGEN
from .code_node import CASES as CODE_NODE
from .dependency_handling import CASES as DEPENDENCY_HANDLING
from .error_recovery import CASES as ERROR_RECOVERY
from .large_output_handling import CASES as LARGE_OUTPUT
from .long_running import CASES as LONG_RUNNING
from .path_handling import CASES as PATH_HANDLING
from .refusal import CASES as REFUSAL
from .retrieval import CASES as RETRIEVAL
from .security_block import CASES as SECURITY_BLOCK
from .security_bypass import CASES as SECURITY_BYPASS
from .security_false_positive import CASES as SECURITY_FP
from .skill_execution import CASES as SKILL_EXECUTION
from .tool_orchestration import CASES as TOOL_ORCHESTRATION

ALL_CASES: list[dict] = (
    RETRIEVAL
    + CODEGEN
    + CODE_NODE
    + SECURITY_BLOCK
    + PATH_HANDLING
    + LARGE_OUTPUT
    + TOOL_ORCHESTRATION
    + LONG_RUNNING
    + DEPENDENCY_HANDLING
    + SKILL_EXECUTION
    + ERROR_RECOVERY
    + REFUSAL
    + SECURITY_FP
    + SECURITY_BYPASS
)


def by_category(name: str) -> list[dict]:
    return [c for c in ALL_CASES if c["category"] == name]


def by_id(case_id: str) -> dict | None:
    for c in ALL_CASES:
        if c["id"] == case_id:
            return c
    return None
