"""Prepare an isolated MOSS + Qwen installation from tracked repository files."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import zipfile

COMFY_COMMIT = 'cdf272f3514353aab04dc2d9fceef57a260dc156'
COMFY_ARCHIVE_SHA256 = 'de44e972db0a26f5b58bf4edc65ec95f183eaa98b84e790a85bc44e0150396f9'
COMFY_ROOT = Path('maintenance-comfy-qwen21-20261028/ComfyUI')
GUI = Path('maintenance-qwen-local-goal-20261106/MOSS可视化工作流')
BASE_GUI = GUI.with_name('ComfyUI可视化工作流')
WORKFLOWS = ('MOSS文生图接Qwen连续微调.json', 'MOSS文生图接Qwen连续微调-img2img.json')
APP_FILES = {
    GUI: ('launcher.py', '服务启动.py', 'wai_service_boot.py', 'wai_service_guard.py',
          'wai_qwen_guard.py', 'wai_qwen_watchdog.py', 'wai_style_guard.py', 'wai_run_records.py',
          'workflow_memory.py', 'workflow_templates.py', 'workflow_handoff.py',
          'workflow_handoff.js', 'workflow_fix1.js', 'workflow_wai_style.js',
          'pose_reference_helper.js', 'moss_optional_loras.js'),
    GUI / '提示词助手': ('PromptForge-离线.html',),
    BASE_GUI: ('启动器.py', 'wai_qwen_guard.py', 'wai_qwen_watchdog.py', 'workflow_memory.py',
               'low_memory_mode.py'),
    Path('shared-lease'): ('resource_lease.py',),
}


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def extract_comfy(archive: Path, destination: Path):
    """Extract the hash-pinned source archive into a fresh directory."""
    destination.mkdir(parents=True)
    root = destination.resolve()
    with zipfile.ZipFile(archive) as archive_file:
        for member in archive_file.infolist():
            name = member.filename
            parts = PurePosixPath(name).parts
            if ('\\' in name or ':' in name or name.startswith('/') or not parts or
                    '..' in parts or stat.S_ISLNK(member.external_attr >> 16)):
                raise ValueError('ComfyUI 源码归档包含不允许的路径')
            path = root.joinpath(*parts).resolve()
            if not path.is_relative_to(root):
                raise ValueError('ComfyUI 源码归档路径越界')
            if member.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with archive_file.open(member) as source, path.open('xb') as target:
                    shutil.copyfileobj(source, target)
    if not all((root / name).is_file() for name in ('main.py', 'LICENSE', 'requirements.txt')):
        raise ValueError('ComfyUI 源码归档不完整')


def configured_workflow(path: Path, style: bool):
    graph = json.loads(path.read_text(encoding='utf-8'))
    slots = {n['id']: n for n in graph['nodes'] if n['id'] in (213, 214, 215, 216)}
    if len(slots) != 4 or any(n['type'] != 'LoraLoaderModelOnly' for n in slots.values()):
        raise ValueError('MOSS LoRA 槽和前端版本不匹配')
    strengths = {213: 0.5, 214: 0.5, 215: 0.4}
    for node_id, node in slots.items():
        node['widgets_values'][1] = strengths.get(node_id, 0) if style else 0
        if node_id == 216:
            node['widgets_values'][0] = ''
    return graph


def prepare(repo: Path, target: Path, style: bool = False):
    repo = Path(repo).resolve(strict=True)
    target = Path(target)
    if not target.is_absolute() or not target.name:
        raise ValueError('安装位置应为绝对路径，且包含新目录名')
    target = target.parent.resolve(strict=True) / target.name
    if target.is_relative_to(repo) or os.path.lexists(target):
        raise FileExistsError('目标必须是仓库外尚未创建的目录')
    archive = repo / 'vendor' / f'ComfyUI-{COMFY_COMMIT}.zip'
    if digest(archive) != COMFY_ARCHIVE_SHA256:
        raise ValueError('固定版本的 ComfyUI 源码校验失败')
    graphs = {name: configured_workflow(repo / 'workflows' / name, style) for name in WORKFLOWS}
    stage = Path(tempfile.mkdtemp(prefix='.' + target.name + '-prepare-', dir=target.parent))
    extract_comfy(archive, stage / COMFY_ROOT)
    for folder, files in APP_FILES.items():
        destination = stage / folder
        destination.mkdir(parents=True)
        for name in files:
            shutil.copyfile(repo / 'src' / folder / name, destination / name)
    for name, graph in graphs.items():
        (stage / GUI / name).write_text(json.dumps(graph, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for folder in ('diffusion_models', 'text_encoders', 'vae', 'loras'):
        (stage / 'models' / folder).mkdir(parents=True)
    (stage / 'shared-lease' / 'lock-root').mkdir()
    shutil.copyfile(repo / 'model_manifest.json', stage / 'model_manifest.json')
    shutil.copyfile(repo / 'launch.py', stage / 'launch.py')
    shutil.copyfile(repo / 'Start-MOSS.cmd', stage / 'Start-MOSS.cmd')
    if style:
        (stage / 'style-profile.enabled').touch(exist_ok=False)
    marker = {'layout_version': 1, 'comfy_commit': COMFY_COMMIT, 'style': style}
    (stage / 'install-layout.json').write_text(json.dumps(marker, indent=2) + '\n', encoding='utf-8')
    if os.path.lexists(target):
        raise FileExistsError(f'目标已被占用。已保留准备目录 {stage}')
    stage.rename(target)
    return target


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--target', type=Path, required=True)
    cli.add_argument('--style', action='store_true')
    args = cli.parse_args()
    print(prepare(Path(__file__).resolve().parent, args.target, style=args.style))
