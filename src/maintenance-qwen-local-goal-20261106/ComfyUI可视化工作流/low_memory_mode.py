"""Opt-in launch option for a local ComfyUI instance.

This only changes a newly started process's pinned-host-memory option.
It does not alter the resource lease, admission guard, model files, or any
other service. It is not evidence that a workload will fit in memory.
"""

FLAG = '--disable-pinned-memory'
LABEL = '低内存模式（减少固定内存，可能变慢）'


def apply_low_memory_option(command, enabled=False):
    """Return an independent command list; append the flag only if opted in."""
    if type(enabled) is not bool:
        raise TypeError('enabled must be an explicit boolean')
    if not isinstance(command, (list, tuple)) or not all(isinstance(x, str) for x in command):
        raise TypeError('command must be a sequence of strings')
    if FLAG in command:
        raise ValueError('the base command must not already contain the optional flag')
    result = list(command)
    if enabled:
        result.append(FLAG)
    return result
