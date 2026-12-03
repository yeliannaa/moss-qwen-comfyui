"""Read-only machine memory snapshot for the isolated ComfyUI panel."""
import ctypes


class MemoryStatus(ctypes.Structure):
    _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [
        (name, ctypes.c_ulonglong) for name in
        ('total', 'available', 'pageTotal', 'pageAvailable',
         'virtualTotal', 'virtualAvailable', 'extended')]


class PerformanceInfo(ctypes.Structure):
    _fields_ = [('cb', ctypes.c_ulong)] + [(name, ctypes.c_size_t) for name in
        ('commitTotal', 'commitLimit', 'commitPeak', 'physicalTotal',
         'physicalAvailable', 'systemCache', 'kernelTotal', 'kernelPaged',
         'kernelNonpaged', 'pageSize')] + [
        (name, ctypes.c_ulong) for name in ('handleCount', 'processCount', 'threadCount')]


def snapshot():
    """Return physical availability and system commit headroom in bytes.

    No process names, images, graph content or prompts are read. Fail closed if
    either Windows query fails; this endpoint does not perform admission checks.
    """
    memory = MemoryStatus()
    memory.length = ctypes.sizeof(memory)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(memory)):
        raise OSError('GlobalMemoryStatusEx failed')
    perf = PerformanceInfo()
    perf.cb = ctypes.sizeof(perf)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(perf), perf.cb):
        raise OSError('GetPerformanceInfo failed')
    if not perf.pageSize or perf.commitTotal > perf.commitLimit:
        raise ValueError('invalid system commit counters')
    return {
        'physical_available_bytes': int(memory.available),
        'system_commit_headroom_bytes': int((perf.commitLimit - perf.commitTotal) * perf.pageSize),
        'physical_submit_gate_bytes': 8 * 1024**3,
    }
