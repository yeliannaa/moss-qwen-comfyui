#!/usr/bin/env python3
"""Offline, read-only deployment preflight; does not open user prompts or pictures."""
import argparse
import ctypes
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path

GIB = 1024 ** 3
ALLOWED = {'diffusion_models', 'text_encoders', 'vae', 'loras'}


def parse_gpus(output):
    result = []
    for line in output.splitlines():
        fields = [part.strip() for part in line.split(',')]
        if len(fields) != 3:
            continue
        try:
            mib = int(fields[1])
            if mib <= 0:
                continue
        except ValueError:
            continue
        result.append({'name': fields[0], 'memory_mib': mib, 'driver': fields[2]})
    return result


def detect_gpus():
    try:
        p = subprocess.run(['nvidia-smi', '--query-gpu=name,memory.total,driver_version',
                            '--format=csv,noheader,nounits'], capture_output=True,
                           text=True, encoding='utf-8', errors='replace', timeout=15,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return parse_gpus(p.stdout) if p.returncode == 0 else []
    except (OSError, subprocess.TimeoutExpired):
        return []


def windows_memory():
    if platform.system() != 'Windows':
        return None

    class MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [('dwLength', ctypes.c_ulong), ('dwMemoryLoad', ctypes.c_ulong)] + [
            (field, ctypes.c_ulonglong) for field in (
                'ullTotalPhys', 'ullAvailPhys', 'ullTotalPageFile', 'ullAvailPageFile',
                'ullTotalVirtual', 'ullAvailVirtual', 'ullAvailExtendedVirtual')]

    class PERFORMANCE_INFORMATION(ctypes.Structure):
        _fields_ = [('cb', ctypes.c_ulong)] + [(field, ctypes.c_size_t) for field in (
            'CommitTotal', 'CommitLimit', 'CommitPeak', 'PhysicalTotal', 'PhysicalAvailable',
            'SystemCache', 'KernelTotal', 'KernelPaged', 'KernelNonpaged', 'PageSize')] + [
            ('HandleCount', ctypes.c_ulong), ('ProcessCount', ctypes.c_ulong),
            ('ThreadCount', ctypes.c_ulong)]

    mem = MEMORYSTATUSEX()
    mem.dwLength = ctypes.sizeof(mem)
    perf = PERFORMANCE_INFORMATION()
    perf.cb = ctypes.sizeof(perf)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem)):
        return None
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(perf), perf.cb):
        return None
    return {'physical_available': mem.ullAvailPhys, 'physical_total': mem.ullTotalPhys,
            'commit_available': max(0, perf.CommitLimit - perf.CommitTotal) * perf.PageSize,
            'commit_limit': perf.CommitLimit * perf.PageSize}


def safe_model_path(root, entry):
    name, folder = entry['filename'], entry['target_subdir']
    if (folder not in ALLOWED or not name or name in ('.', '..') or
            '/' in name or '\\' in name or ':' in name):
        raise ValueError('Unsafe manifest path')
    return Path(root) / folder / name


def inspect_models(root, entries):
    results = []
    for entry in entries:
        path = safe_model_path(root, entry)
        try:
            actual_size = path.stat().st_size
            status = 'SIZE_MATCH' if actual_size == entry['local_size_bytes'] else 'SIZE_MISMATCH'
        except FileNotFoundError:
            actual_size, status = None, 'MISSING'
        except OSError:
            actual_size, status = None, 'UNREADABLE'
        results.append({'filename': entry['filename'], 'requirement': entry['requirement'],
                        'status': status, 'size_bytes': actual_size,
                        'expected_bytes': entry['local_size_bytes']})
    return results


def existing_ancestor(path):
    path = Path(path).absolute()
    while not path.exists():
        if path.parent == path:
            raise FileNotFoundError('No existing ancestor of install root')
        path = path.parent
    return path


def report(os_name, gpus, memory, disk_free, models):
    failures = []
    incomplete = False
    if os_name != 'Windows':
        failures.append('不是 Windows：此包的启动器面向 Windows，需另行适配。')
    if not gpus:
        failures.append('未检测到可用的 NVIDIA GPU 或 nvidia-smi；无法按本包直接验证 CUDA 生图。')
    lines = ['离线部署预检（不读取提示词、图片或日志，不修改系统）']
    lines += ['系统：' + os_name]
    for gpu in gpus:
        lines.append('显卡：{}；显存 {:.2f} GiB；驱动 {}'.format(
            gpu['name'], gpu['memory_mib'] / 1024, gpu['driver']))
    if memory:
        lines.append('可用物理内存：{:.2f} GiB / {:.2f} GiB'.format(
            memory['physical_available'] / GIB, memory['physical_total'] / GIB))
        lines.append('系统提交余量：{:.2f} GiB / 提交上限 {:.2f} GiB'.format(
            memory['commit_available'] / GIB, memory['commit_limit'] / GIB))
    else:
        lines.append('物理内存或系统提交余量：未能读取，不能据此判断运行是否安全。')
    if disk_free is not None:
        lines.append('目标所在磁盘可用空间：{:.2f} GiB'.format(disk_free / GIB))
    if models is not None:
        for item in models:
            lines.append('{} [{}] {}'.format(item['status'], item['requirement'], item['filename']))
        missing_bytes = sum(item['expected_bytes'] for item in models
                            if item['requirement'] == 'core'
                            and item['status'] != 'SIZE_MATCH')
        incomplete = missing_bytes > 0
        lines.append('缺失或大小不符的核心权重合计约 {:.2f} GiB（另需预留运行环境和输出空间）。'.format(missing_bytes / GIB))
        if disk_free is not None and disk_free < missing_bytes:
            lines.append('空间不足以容纳上述待准备文件；还需预留软件、下载临时文件和输出空间。')
        lines.append('大小一致仅表示文件尺寸一致，不代表哈希或权重内容一致。')
    else:
        lines.append('未指定 --models-dir，跳过模型文件检查。')
    lines += ['本检查不进行 GPU 采样或内存压力测试；显存和内存的可运行性仍需实测。',
              '生图资源门槛以部署工作流的现有保护为准，不会由本脚本修改。']
    lines.extend('未通过：' + failure for failure in failures)
    if incomplete:
        lines.append('部署素材尚未齐备；这不表示硬件测试失败。')
    return ('\n'.join(lines), 2 if failures else (1 if incomplete else 0))


def main(argv=None):
    parser = argparse.ArgumentParser(description='离线、只读检查 Windows/NVIDIA、内存及指定模型目录')
    parser.add_argument('--install-root', default='.', help='安装目标所在目录（不创建目录）')
    parser.add_argument('--models-dir', help='ComfyUI models 目录；未指定则不检查权重')
    args = parser.parse_args(argv)
    manifest_path = Path(__file__).with_name('model_manifest.json')
    with manifest_path.open('r', encoding='utf-8') as stream:
        manifest = json.load(stream)
    try:
        disk = shutil.disk_usage(existing_ancestor(args.install_root)).free
        models = inspect_models(args.models_dir, manifest['models']) if args.models_dir else None
        text, status = report(platform.system(), detect_gpus(), windows_memory(), disk, models)
    except (OSError, ValueError, KeyError) as exc:
        print('预检失败：{}'.format(exc), file=sys.stderr)
        return 2
    print(text)
    return status


if __name__ == '__main__':
    raise SystemExit(main())
