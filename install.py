"""Prepare and install the standalone Windows MOSS + Qwen ComfyUI runtime."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig
import venv

import download_core
import preflight
from prepare_portable import prepare


REPO = Path(__file__).resolve().parent
COMFY_COMMIT = 'cdf272f3514353aab04dc2d9fceef57a260dc156'
COMFY_PATH = Path('maintenance-comfy-qwen21-20261028') / 'ComfyUI'
PYTORCH_INDEX = 'https://download.pytorch.org/whl/cu130'
PYTORCH = ('torch==2.14.1+cu130', 'torchvision==0.29.1+cu130')
READY_MEMORY = 8 * preflight.GIB
CUDA_PROBE = r'''
import importlib.metadata as metadata
import torch
import torchvision
import tkinter

for package in ('comfyui-frontend-package', 'comfy-kitchen', 'comfy-aimdo'):
    print(package + ' ' + metadata.version(package))
print(f'PyTorch {torch.__version__}, torchvision {torchvision.__version__}, CUDA runtime {torch.version.cuda}')
if torch.__version__ != '2.14.1+cu130' or torchvision.__version__ != '0.29.1+cu130' or torch.version.cuda != '13.0':
    raise SystemExit('CUDA wheel versions do not match this release. Run the installer again.')
if not torch.cuda.is_available():
    raise SystemExit('CUDA is unavailable. Check the NVIDIA GPU and CUDA 13.0 compatible driver.')
for i in range(torch.cuda.device_count()):
    gpu = torch.cuda.get_device_properties(i)
    print(f'CUDA {i}: {gpu.name}, capability {gpu.major}.{gpu.minor}, {gpu.total_memory / 1024**3:.2f} GiB VRAM')
print('PyTorch CUDA wheel architectures: ' + ', '.join(torch.cuda.get_arch_list()))
# A tiny operation checks the default device can execute this wheel's kernels.
if (torch.ones(1, device='cuda') + 1).item() != 2:
    raise SystemExit('CUDA arithmetic returned an unexpected result.')
'''


def check_platform():
    if (sys.platform != 'win32' or sys.version_info[:2] != (3, 13)
            or sys.implementation.name != 'cpython' or sysconfig.get_platform() != 'win-amd64'
            or sysconfig.get_config_var('Py_GIL_DISABLED')):
        raise RuntimeError('请使用 Windows x64 上的普通 CPython 3.13，命令为 py -3.13。')


def read_layout(target, style):
    marker = target / 'install-layout.json'
    if not marker.is_file() or marker.is_symlink():
        raise ValueError('该目录缺少本项目的安装标记，请指定一个尚不存在的独立目标目录。')
    state = json.loads(marker.read_text(encoding='utf-8'))
    if (not isinstance(state, dict) or state.get('layout_version') != 1
            or state.get('comfy_commit') != COMFY_COMMIT or type(state.get('style')) is not bool):
        raise ValueError('目标目录的安装布局或 ComfyUI 版本与本发行版不匹配。')
    if style is not None and state['style'] != style:
        raise ValueError('目标目录已用另一种模型配置准备。请改用尚不存在的新目录。')
    for path in (target / 'launch.py', target / COMFY_PATH / 'requirements.txt'):
        if not path.is_file() or not path.resolve().is_relative_to(target):
            raise ValueError('安装目录缺少运行文件，或运行文件位于安装目录之外。')
    for path in (target / 'models', target / '.venv'):
        if path.resolve() != path or (path.exists() and not path.is_dir()):
            raise ValueError(f'{path.name} 必须是安装目录内的普通目录。')
    return state['style']


@contextmanager
def install_lock(target):
    import msvcrt

    path = target / '.install.lock'
    if path.resolve() != path:
        raise ValueError('安装锁必须位于安装目录内。')
    with path.open('a+b') as stream:
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError('该目录已经有安装程序正在运行。') from exc
        try:
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def install_dependencies(target):
    environment = target / '.venv'
    python = environment / 'Scripts' / 'python.exe'
    cfg = environment / 'pyvenv.cfg'
    if environment.exists() and not cfg.is_file():
        if any(environment.iterdir()):
            raise ValueError('现有 .venv 不是完整的虚拟环境，请使用新的安装目录。')
    if not python.is_file():
        print('建立项目专用 Python 虚拟环境', flush=True)
        venv.EnvBuilder(with_pip=True).create(environment)
    if python.resolve() != python:
        raise ValueError('虚拟环境 Python 必须位于安装目录内。')
    # A copied global interpreter or an environment configured to see global
    # site-packages must never receive package installation commands.
    subprocess.run([str(python), '-I', '-c',
                    'import pathlib, sys; root = pathlib.Path(sys.argv[1]); '
                    'cfg = (root / "pyvenv.cfg").read_text(encoding="utf-8"); '
                    'local = any(line.partition("=")[0].strip().lower() == "include-system-site-packages" '
                    'and line.partition("=")[2].strip().lower() == "false" for line in cfg.splitlines()); '
                    'sys.exit(0 if local and pathlib.Path(sys.prefix).resolve() == root '
                    'and sys.prefix != sys.base_prefix and sys.version_info[:2] == (3, 13) else 1)',
                    str(environment)], check=True)
    # An interrupted ensurepip pass can leave a valid venv but no pip package.
    pip_check = subprocess.run([str(python), '-I', '-m', 'pip', '--version'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if pip_check.returncode:
        subprocess.run([str(python), '-I', '-m', 'ensurepip', '--upgrade'], check=True)
    pip = [str(python), '-I', '-m', 'pip', '--isolated', '--disable-pip-version-check',
           '--cache-dir', str(target / '.pip-cache')]
    pip_install = [*pip, 'install', '--no-input', '--only-binary=:all:']
    print('安装 PyTorch CUDA 13.0', flush=True)
    subprocess.run([*pip_install, '--no-deps', '--index-url', PYTORCH_INDEX, *PYTORCH], check=True)
    print('安装固定 ComfyUI 提交所需依赖', flush=True)
    subprocess.run([*pip_install, '--index-url', 'https://pypi.org/simple',
                    '-c', str(REPO / 'constraints-win-cu130.txt'),
                    '-r', str(target / COMFY_PATH / 'requirements.txt')], check=True)


def get_model_entries():
    data = json.loads((REPO / 'model_manifest.json').read_text(encoding='utf-8'))
    entries = data['models']
    if sum(item['requirement'] == 'core' for item in entries) != 6:
        raise ValueError('核心模型清单不完整。')
    return entries


def required_entries(entries, style):
    return [entry for entry in entries if entry['requirement'] == 'core'
            or (style and entry['requirement'] == 'style_profile')]


def model_status(path, entry, verify):
    if not path.is_file():
        return '缺少文件'
    if path.stat().st_size != entry['local_size_bytes']:
        return '文件大小不符'
    if not verify:
        return '大小一致'
    expected = entry.get('official_source_sha256') or entry.get('local_sha256')
    if not expected:
        return '缺少校验值'
    return 'SHA-256 一致' if download_core.sha256_file(path) == expected else 'SHA-256 不符'


def download_models(root, entries):
    missing_bytes = 0
    for entry in entries:
        if entry['requirement'] != 'core':
            continue
        destination = preflight.safe_model_path(root, entry)
        if not destination.exists():
            part = destination.with_name(destination.name + '.part')
            current = part.stat().st_size if part.is_file() and not part.is_symlink() else 0
            missing_bytes += max(0, entry['local_size_bytes'] - current)
    if shutil.disk_usage(root).free < missing_bytes:
        raise RuntimeError(f'目标盘剩余空间不足。核心权重仍需约 {missing_bytes / preflight.GIB:.2f} GiB。')
    print('下载六个核心模型并校验 SHA-256', flush=True)
    complete = True
    for entry in entries:
        if entry['requirement'] != 'core':
            continue
        path = preflight.safe_model_path(root, entry)
        try:
            if path.exists():
                status = model_status(path, entry, verify=True)
                ready = status == 'SHA-256 一致'
            else:
                status = download_core.download_one(root, entry)
                ready = status == 'DOWNLOADED_SHA_VERIFIED'
        except (ValueError, OSError) as exc:
            # HTTP exception text can contain a signed redirect URL.
            status, ready = type(exc).__name__, False
        print(f'{entry["filename"]}  {status}', flush=True)
        complete &= ready
    return complete


def doctor(target, entries, style, verify):
    python = target / '.venv' / 'Scripts' / 'python.exe'
    ready = True
    print('检查 Python、依赖及 CUDA', flush=True)
    if not python.is_file() or python.resolve() != python:
        print('未找到项目虚拟环境，请运行安装命令。')
        ready = False
    else:
        for args in (('-m', 'pip', 'check'), ('-c', CUDA_PROBE)):
            result = subprocess.run([str(python), '-I', '-X', 'utf8', *args])
            ready &= result.returncode == 0
    memory = preflight.windows_memory()
    if memory is None:
        print('无法读取 Windows 资源状态。')
        ready = False
    else:
        physical = memory['physical_available']
        commit = memory['commit_available']
        print(f'当前可用物理内存 {physical / preflight.GIB:.2f} GiB，系统提交余量 {commit / preflight.GIB:.2f} GiB。')
        if min(physical, commit) < READY_MEMORY:
            print('当前资源低于启动保护要求的 8 GiB / 8 GiB。')
            ready = False
    root = target / 'models'
    print('检查所选配置所需模型', flush=True)
    for entry in required_entries(entries, style):
        path = preflight.safe_model_path(root, entry)
        status = model_status(path, entry, verify)
        print(f'{entry["target_subdir"]}/{entry["filename"]}  {status}', flush=True)
        ready &= status in ('大小一致', 'SHA-256 一致')
    return ready


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', type=Path, required=True, help='独立安装目录')
    parser.add_argument('--style', action='store_true', default=None, help='启用需要额外 LoRA 的风格配置')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--prepare-only', action='store_true', help='只展开 ComfyUI 和工作流，离线')
    mode.add_argument('--doctor', action='store_true', help='检查已有安装，离线')
    parser.add_argument('--download-core', action='store_true', help='从官方来源下载六个核心模型')
    parser.add_argument('--accept-licenses', action='store_true', help='已阅读并接受所下载模型的使用条款')
    parser.add_argument('--verify-models', action='store_true', help='同时校验模型 SHA-256，可能耗时数分钟')
    args = parser.parse_args(argv)
    if args.download_core and (args.prepare_only or args.doctor):
        parser.error('--download-core 只适用于安装模式。')
    if args.download_core and not args.accept_licenses:
        parser.error('阅读模型许可证后，再使用 --download-core --accept-licenses。')
    if args.prepare_only and args.verify_models:
        parser.error('--verify-models 需要已具备模型的安装目录。')

    try:
        check_platform()
        target = args.target.resolve()
        if not target.exists():
            if args.doctor:
                raise FileNotFoundError('安装目录不存在，请先准备运行文件。')
            print('准备独立 ComfyUI 和工作流', flush=True)
            prepare(REPO, target, style=bool(args.style))
        style = read_layout(target, args.style)
        if args.prepare_only:
            print(f'运行文件已准备：{target}')
            return 0

        models = get_model_entries()
        download_ready = True
        if not args.doctor:
            with install_lock(target):
                install_dependencies(target)
                if args.download_core:
                    download_ready = download_models(target / 'models', models)
        ready = doctor(target, models, style, args.verify_models)
        if ready and download_ready:
            print(f'安装检查通过。双击 {target / "Start-MOSS.cmd"}，再使用示例完成首次生图验证。')
            return 0
        print('当前安装尚未具备全部启动条件。按上面的检查结果补齐后，使用 --doctor 复查。')
        return 1
    except subprocess.CalledProcessError as exc:
        print(f'依赖准备失败，子进程退出码 {exc.returncode}。解决上方错误后用同一个安装目录重试。', file=sys.stderr)
        return 2
    except (OSError, RuntimeError, ValueError, KeyError) as exc:
        print(f'安装检查失败：{exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
