"""Emergency guard for the disposable WAI → Qwen integration smoke test.

This module does not modify the production service's own resource policy.
"""
GIB = 1024**3
PHYSICAL_MIN = 2 * GIB
COMMIT_MIN = 3 * GIB


def require_wai_capacity(sample):
    """Admission for the new WAI service; Qwen's existing policy is unchanged."""
    physical = sample.get('physical_available_bytes')
    commit = sample.get('system_commit_headroom_bytes')
    if not isinstance(physical, int) or not isinstance(commit, int) or min(physical, commit) < 8*GIB:
        raise RuntimeError('物理可用内存及系统提交余量均需达到 8 GiB，请释放内存后重试。')


class RuntimeResourceGuard(RuntimeError):
    """The isolated test must immediately interrupt its own execution."""


def check_runtime(memory):
    """Fail closed on missing counters, physical <2 GiB or commit <3 GiB."""
    physical = memory.get('physical_available_bytes')
    commit = memory.get('system_commit_headroom_bytes')
    if not isinstance(physical, int) or not isinstance(commit, int) or min(physical, commit) < 0:
        raise RuntimeResourceGuard('resource counters unavailable')
    if physical < PHYSICAL_MIN or commit < COMMIT_MIN:
        raise RuntimeResourceGuard(f'runtime resources below limit: '
                                   f'physical={physical/GIB:.2f} GiB, commit={commit/GIB:.2f} GiB')
