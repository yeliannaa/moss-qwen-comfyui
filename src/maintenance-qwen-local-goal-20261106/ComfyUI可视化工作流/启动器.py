"""Launch only this project's offline ComfyUI instance; no QQ or Harness access."""
import ctypes
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import tkinter as tk
from tkinter import filedialog, messagebox
import urllib.request
import webbrowser

HERE = Path(__file__).resolve().parent


def load_local(name, filename):
    """Load helpers by fixed path: the desktop VBS starts Python with -I."""
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


require_wai_capacity = load_local('wai_qwen_guard', 'wai_qwen_guard.py').require_wai_capacity
TestWatchdog = load_local('wai_qwen_watchdog', 'wai_qwen_watchdog.py').TestWatchdog
memory_snapshot = load_local('qwen_launcher_memory', 'workflow_memory.py').snapshot
WORKSPACE = HERE.parent.parent
TASK = WORKSPACE / 'maintenance-posegallery-20261030'
OLD = WORKSPACE / 'maintenance-comfy-qwen21-20261028'
ROOT = OLD / 'ComfyUI'
PYTHON = WORKSPACE / '.venv' / 'Scripts' / 'python.exe'
LEASE = WORKSPACE / 'shared-lease' / 'resource_lease.py'
MODELS = WORKSPACE / 'models'
LEGACY = WORKSPACE / '.venv' / 'Lib' / 'site-packages'
TRAIN = LEGACY
URL = 'http://127.0.0.1:19921'
DEFAULT_OUTPUT = HERE / '输出'
OUTPUT_CONFIG = HERE / '用户数据' / 'qwen-output-settings.json'
WORKFLOWS = {
    'text': ('文生图', 'text_to_image'),
    'edit': ('图生图', 'image_to_image'),
    'combined': ('文生图接微调', 'text_and_edit'),
    'wai_combined': ('WAI 文生图接 Qwen 微调', 'wai_text_and_qwen_edit'),
}


def read_output_directory():
    """Read the selected output location without silently discarding bad settings."""
    if not OUTPUT_CONFIG.exists():
        return DEFAULT_OUTPUT
    with OUTPUT_CONFIG.open('r', encoding='utf-8') as stream:
        settings = json.load(stream)
    selected = settings.get('output_directory') if isinstance(settings, dict) else None
    if not isinstance(selected, str) or not selected.strip():
        raise ValueError('保存位置设置无效，请重新选择。')
    selected = Path(selected)
    if not selected.is_absolute():
        raise ValueError('保存位置不是绝对路径，请重新选择。')
    return selected


def check_output_directory(path):
    """Check the selected folder by writing a unique, automatically removed probe."""
    path = Path(path)
    if not path.is_absolute() or not path.is_dir():
        raise ValueError('保存位置不存在或无法访问：' + str(path))
    try:
        with tempfile.TemporaryFile(mode='w+b', prefix='.qwen-output-check-', dir=path) as probe:
            probe.write(b'qwen-output-check')
            probe.flush()
    except OSError as exc:
        raise OSError('保存位置无法写入，请检查磁盘和权限：' + str(path) + '；' + str(exc)) from exc


def write_output_directory(path):
    """Persist a selected existing writable folder atomically in the project's user data."""
    path = Path(path)
    check_output_directory(path)
    OUTPUT_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=OUTPUT_CONFIG.parent,
                                         prefix='.qwen-output-', suffix='.tmp', delete=False) as stream:
            temp_name = stream.name
            json.dump({'output_directory': str(path)}, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, OUTPUT_CONFIG)
    finally:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)


def make_command(low_memory=False, output_directory=None, wai_safe=False):
    output_directory = DEFAULT_OUTPUT if output_directory is None else Path(output_directory)
    service = 'wai_service_boot.py' if wai_safe else '服务启动.py'
    command = [str(PYTHON), '-I', '-B', str(HERE / service), str(ROOT), str(OLD / 'deps'), str(LEGACY),
            str(TRAIN), str(ROOT / 'main.py'), '--listen', '127.0.0.1', '--port', '19921',
            '--base-directory', str(TASK), '--models-directory', str(MODELS),
            '--extra-model-paths-config', str(TASK / 'native/fix_author_768_paths.yaml'),
            '--output-directory', str(output_directory), '--input-directory', str(HERE / '输入'),
            '--temp-directory', str(HERE / '临时文件'), '--user-directory', str(HERE / '用户数据'),
            '--lowvram', '--offline', '--disable-metadata', '--disable-all-custom-nodes',
            '--whitelist-custom-nodes', 'pose_gallery_fix_author_768', '--disable-auto-launch']
    if wai_safe:
        command[command.index('--whitelist-custom-nodes') + 2:command.index('--whitelist-custom-nodes') + 2] = ['scoped_oft']
        command.extend(['--extra-model-paths-config', str(HERE/'wai_extra_paths.yaml')])
    spec = importlib.util.spec_from_file_location('qwen_low_memory_option', HERE / 'low_memory_mode.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.apply_low_memory_option(command, low_memory or wai_safe)


def load_lease():
    spec = importlib.util.spec_from_file_location('local_qwen_resource_lease', LEASE)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.ResourceLease()


def port_free():
    with socket.socket() as sock:
        try:
            sock.bind(('127.0.0.1', 19921))
            return True
        except OSError:
            return False


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title('本地 Qwen · ComfyUI 工作流')
        self.root.geometry('700x480')
        self.root.resizable(False, False)
        self.child = None
        self.lease = None
        self.log = None
        self.deadline = 0
        self.ready = False
        self.pending_workflow = None
        self.low_memory = tk.BooleanVar(value=False)
        self.active_low_memory = False
        self.active_wai = False
        self.wai_watchdog = None
        self.wai_watchdog_log = None
        self.output_dir = None
        self.output_dir_error = None
        try:
            self.output_dir = read_output_directory()
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            self.output_dir_error = str(exc)
        self.output_display = tk.StringVar(value=self.output_description())
        self.status = tk.StringVar(value='未启动')
        tk.Label(self.root, text='本地 Qwen · ComfyUI 工作流', font=('Microsoft YaHei UI', 15, 'bold')).pack(pady=(16, 8))
        tk.Label(self.root, textvariable=self.status, wraplength=500).pack(pady=4)
        buttons = tk.Frame(self.root)
        buttons.pack(pady=12)
        tk.Button(buttons, text='启动并打开界面', command=self.start, width=16).pack(side='left', padx=5)
        tk.Button(buttons, text='打开界面', command=self.open_ui, width=12).pack(side='left', padx=5)
        tk.Button(buttons, text='停止本实例', command=self.stop, width=12).pack(side='left', padx=5)
        self.low_memory_checkbox = tk.Checkbutton(
            self.root, text='低内存模式：减少固定内存，可能变慢（启动前勾选）', variable=self.low_memory)
        self.low_memory_checkbox.pack(pady=(0, 8))
        workflows = tk.Frame(self.root)
        workflows.pack(pady=(0, 12))
        tk.Button(workflows, text='打开文生图工作流', command=lambda: self.start('text'), width=18).pack(side='left', padx=3)
        tk.Button(workflows, text='打开图生图工作流', command=lambda: self.start('edit'), width=18).pack(side='left', padx=3)
        tk.Button(workflows, text='文生图/图生图一体', command=lambda: self.start('combined'), width=18).pack(side='left', padx=3)
        tk.Button(self.root, text='WAI 文生图 → Qwen 连续微调', command=lambda: self.start('wai_combined'), width=32).pack(pady=(0, 12))
        files = tk.Frame(self.root)
        files.pack(pady=(0, 10))
        tk.Button(files, text='打开工作流文件夹', command=lambda: os.startfile(HERE), width=18).pack(side='left', padx=5)
        tk.Button(files, text='打开输出文件夹', command=self.open_output, width=18).pack(side='left', padx=5)
        tk.Button(files, text='选择保存位置', command=self.choose_output, width=18).pack(side='left', padx=5)
        tk.Label(self.root, textvariable=self.output_display, wraplength=650, justify='left', fg='#555').pack(pady=(0, 8))
        tk.Label(self.root, text='运行期间请保持此窗口打开；退出会停止本实例。', fg='#555').pack()
        self.root.protocol('WM_DELETE_WINDOW', self.close)

    def start(self, workflow=None):
        if self.child and self.child.poll() is None:
            if workflow == 'wai_combined' and not self.active_wai:
                messagebox.showinfo('请先保存工作流', 'WAI 工作流需要独立的低内存保护实例。请先完成任务并保存工作流，停止本实例后再打开 WAI 工作流。')
                return
            if self.active_wai and workflow in ('text', 'edit', 'combined'):
                messagebox.showinfo('请先保存工作流', '当前为 WAI 独立保护实例。请先完成任务并保存工作流，停止本实例后再打开原 Qwen 工作流。')
                return
            if self.ready:
                self.open_ui(workflow)
            elif workflow:
                self.pending_workflow = workflow
                self.status.set('正在启动，准备打开' + WORKFLOWS[workflow][0] + '工作流……')
            return
        try:
            wai_safe = workflow == 'wai_combined'
            if not port_free():
                raise RuntimeError('端口 19921 已被占用，请先关闭之前的本地界面；不会停止其他程序。')
            if self.output_dir is None:
                raise RuntimeError('保存位置设置无效，请先点击“选择保存位置”重新选择。')
            if self.output_dir == DEFAULT_OUTPUT:
                DEFAULT_OUTPUT.mkdir(parents=True, exist_ok=True)
            check_output_directory(self.output_dir)
            if wai_safe:
                require_wai_capacity(memory_snapshot())
            for path in (PYTHON, ROOT / 'main.py', LEASE, MODELS):
                if not path.exists():
                    raise RuntimeError('缺少依赖：' + str(path))
            for name in ('输出', '输入', '临时文件', '用户数据', '运行日志', 'profile/roaming', 'profile/local', 'cache'):
                (HERE / name).mkdir(parents=True, exist_ok=True)
            self.lease = load_lease()
            self.lease.__enter__()  # existing shared lease also checks 8 GiB physical RAM
            allowed = {'SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','PATH','NUMBER_OF_PROCESSORS',
                       'PROCESSOR_ARCHITECTURE','PROCESSOR_IDENTIFIER','CUDA_PATH'}
            env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
            env.update({'USERPROFILE': str(HERE / 'profile'), 'APPDATA': str(HERE / 'profile/roaming'),
                        'LOCALAPPDATA': str(HERE / 'profile/local'), 'TEMP': str(HERE / '临时文件'),
                        'TMP': str(HERE / '临时文件'), 'XDG_CACHE_HOME': str(HERE / 'cache'),
                        'HF_HOME': str(HERE / 'cache/hf'), 'TORCH_HOME': str(HERE / 'cache/torch'),
                        'CUDA_CACHE_PATH': str(HERE / 'cache/cuda'), 'MPLCONFIGDIR': str(HERE / 'cache/mpl'),
                        'HF_HUB_OFFLINE':'1', 'TRANSFORMERS_OFFLINE':'1', 'HF_HUB_DISABLE_TELEMETRY':'1',
                        'DO_NOT_TRACK':'1', 'PYTHONNOUSERSITE':'1', 'PYTHONDONTWRITEBYTECODE':'1'})
            env['QWEN_VIS_LEASE_TOKEN'] = self.lease.token.decode('ascii')
            env['QWEN_VIS_LEASE_ID'] = ','.join(str(x) for x in self.lease.file_id)
            env['QWEN_VIS_LEASE_MODULE'] = str(LEASE)
            self.log = (HERE / '运行日志' / 'comfyui.log').open('ab')
            self.active_wai = wai_safe
            self.active_low_memory = bool(self.low_memory.get()) or wai_safe
            self.low_memory_checkbox.configure(state='disabled')
            self.child = subprocess.Popen(make_command(self.active_low_memory, self.output_dir, wai_safe=wai_safe), cwd=ROOT, env=env, stdout=self.log,
                                          stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
            if wai_safe:
                # Capture this exact child handle, never a later process or an
                # unrelated existing service. This watchdog exists only in
                # the WAI entry and cannot change the Qwen entry policy.
                owned = self.child
                self.wai_watchdog_log = (HERE / '运行日志' / 'wai-resource-watchdog.jsonl').open('a', encoding='utf8', buffering=1)
                def terminate_owned():
                    if owned.poll() is None:
                        owned.terminate()
                def record(sample):
                    self.wai_watchdog_log.write(json.dumps(sample) + '\n')
                self.wai_watchdog = TestWatchdog(memory_snapshot, terminate_owned, record)
                self.wai_watchdog.start()
            self.deadline = time.monotonic() + 180
            self.ready = False
            self.pending_workflow = workflow
            self.status.set('正在启动，首次加载可能需要一两分钟……')
            self.root.after(1000, self.poll)
        except Exception as exc:
            self.cleanup()
            messagebox.showerror('启动失败', f'{exc}\n\n如果显示 POSE_MEMORY_LOW，请释放内存到 8 GiB 以上；POSE_RESOURCE_BUSY 表示共享生图资源正被占用。')

    def poll(self):
        if not self.child:
            return
        if self.child.poll() is not None:
            emergency = bool(self.wai_watchdog and self.wai_watchdog.emergency.is_set())
            self.cleanup()
            self.status.set('资源保护已停止 WAI 实例，请释放内存后重试。' if emergency else '启动失败，请查看运行日志。')
            return
        if time.monotonic() > self.deadline:
            self.cleanup()
            self.status.set('启动超时，请查看运行日志。')
            return
        try:
            self.lease.assert_owned()
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(URL + '/system_stats', timeout=1) as response:
                if response.status != 200:
                    raise OSError('not ready')
            self.ready = True
            mode = 'WAI 低内存保护模式' if self.active_wai else ('低内存模式' if self.active_low_memory else '标准模式')
            self.status.set('已就绪（' + mode + '）。点击下方按钮打开对应工作流。')
            self.open_ui(self.pending_workflow)
            self.pending_workflow = None
            self.root.after(3000, self.monitor)
        except Exception:
            self.root.after(1000, self.poll)

    def monitor(self):
        if not self.child:
            return
        try:
            if self.child.poll() is not None:
                raise RuntimeError('服务已退出')
            self.lease.assert_owned()
            self.root.after(3000, self.monitor)
        except Exception:
            emergency = bool(self.wai_watchdog and self.wai_watchdog.emergency.is_set())
            self.cleanup()
            self.status.set('资源保护已停止 WAI 实例，请释放内存后重试。' if emergency else '服务已退出或资源锁发生变化，请检查运行日志。')

    def open_ui(self, workflow=None):
        if self.child and self.child.poll() is None and self.ready:
            if workflow:
                _, template = WORKFLOWS[workflow]
                webbrowser.open_new_tab(f'{URL}/?template={template}&source=qwen_local')
            else:
                webbrowser.open(URL)
        else:
            messagebox.showinfo('提示', '请先点击“启动并打开界面”。')

    def output_description(self):
        if self.output_dir is None:
            return '保存位置设置无效，请重新选择。'
        return '保存位置：' + str(self.output_dir)

    def choose_output(self):
        if self.child and self.child.poll() is None:
            messagebox.showinfo('请先停止', '请等待当前任务完成并点击“停止本实例”，再更改保存位置。')
            return
        initial = self.output_dir if self.output_dir and self.output_dir.is_dir() else HERE
        chosen = filedialog.askdirectory(parent=self.root, title='选择图片保存位置',
                                         initialdir=str(initial), mustexist=True)
        if not chosen:
            return
        try:
            path = Path(chosen)
            write_output_directory(path)
            self.output_dir = path
            self.output_dir_error = None
            self.output_display.set(self.output_description())
            self.status.set('保存位置已更新；启动后新图片将保存到这里。')
        except (OSError, ValueError) as exc:
            messagebox.showerror('设置保存位置失败', str(exc))

    def open_output(self):
        try:
            if self.output_dir is None:
                raise RuntimeError('保存位置设置无效，请先重新选择。')
            if self.output_dir == DEFAULT_OUTPUT:
                DEFAULT_OUTPUT.mkdir(parents=True, exist_ok=True)
            elif not self.output_dir.is_dir():
                raise RuntimeError('保存位置不存在或无法访问，请检查磁盘或重新选择：' + str(self.output_dir))
            os.startfile(self.output_dir)
        except (OSError, RuntimeError) as exc:
            messagebox.showerror('打开保存位置失败', str(exc))

    def cleanup(self):
        self.ready = False
        self.pending_workflow = None
        if self.child:
            if self.child.poll() is None:
                self.child.terminate()
                try:
                    self.child.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    self.child.kill()
                    self.child.wait(timeout=10)
            self.child = None
        if self.wai_watchdog:
            self.wai_watchdog.close()
            self.wai_watchdog = None
        if self.wai_watchdog_log:
            self.wai_watchdog_log.close()
            self.wai_watchdog_log = None
        if self.log:
            self.log.close()
            self.log = None
        if self.lease:
            self.lease.__exit__(None, None, None)
            self.lease = None
        self.low_memory_checkbox.configure(state='normal')
        self.active_low_memory = False
        self.active_wai = False

    def stop(self):
        self.cleanup()
        self.status.set('已停止本实例。')

    def close(self):
        self.cleanup()
        self.root.destroy()


if __name__ == '__main__':
    App().root.mainloop()
