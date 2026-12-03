"""Independent MOSS → Qwen launcher; reuse the established safety policy."""
import importlib.util
import os
from pathlib import Path
import socket
import sys
import tkinter as tk
from tkinter import filedialog, messagebox
import webbrowser

HERE = Path(__file__).resolve().parent
PROMPT_HELPER = HERE / '提示词助手' / 'PromptForge-离线.html'
OLD_GUI = HERE.parent / 'ComfyUI可视化工作流'
spec = importlib.util.spec_from_file_location('moss_reused_launcher', OLD_GUI / '启动器.py')
base = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = base
spec.loader.exec_module(base)

# Rebind only runtime locations on the imported module.  The original Qwen/WAI
# launcher remains untouched and retains its own settings and process handle.
base.HERE = HERE
base.URL = 'http://127.0.0.1:19922'
base.DEFAULT_OUTPUT = HERE / '输出'
base.OUTPUT_CONFIG = HERE / '用户数据' / 'moss-output-settings.json'
base.WORKFLOWS = {'wai_combined': ('MOSS 文生图 / Qwen 微调', 'moss_qwen')}

def port_free():
    with socket.socket() as sock:
        try:
            sock.bind(('127.0.0.1', 19922))
            return True
        except OSError:
            return False

base.port_free = port_free

def make_command(low_memory=False, output_directory=None, wai_safe=False):
    """Dedicated instance, same guarded WAI boot and existing Qwen paths."""
    if not wai_safe:
        raise ValueError('MOSS must use the guarded service')
    output = base.DEFAULT_OUTPUT if output_directory is None else Path(output_directory)
    return [str(base.PYTHON), '-I', '-B', str(HERE / 'wai_service_boot.py'),
            str(base.ROOT), str(base.OLD / 'deps'), str(base.LEGACY), str(base.TRAIN),
            str(base.ROOT / 'main.py'), '--listen', '127.0.0.1', '--port', '19922',
            '--base-directory', str(base.ROOT), '--models-directory', str(base.MODELS),
            '--output-directory', str(output), '--input-directory', str(HERE / '输入'),
            '--temp-directory', str(HERE / '临时文件'), '--user-directory', str(HERE / '用户数据'),
            '--lowvram', '--offline', '--disable-metadata', '--disable-all-custom-nodes',
            '--disable-auto-launch',
            '--disable-pinned-memory']

base.make_command = make_command

REQUIRED_MODELS = {
    'diffusion_models': ('moss_image_sft_int8_convrot.safetensors', 'qwen_image_2.1_int8_convrot.safetensors'),
    'text_encoders': ('qwen3.5_9b_int8_convrot.safetensors', 'qwen3vl_8b_int8_convrot.safetensors'),
    'vae': ('flux2-vae.safetensors', 'qwen_image_2.1_vae_bf16.safetensors'),
}
STYLE_MODELS = ('chenbin_style_v2_blush_1500step_rank32.safetensors',
                'FFF_MOSS-Alba-style-v1.safetensors', 'moss_context_detail_sft_v1.safetensors')

class App(base.App):
    def __init__(self):
        self.root = tk.Tk()
        self.root.title('本地 MOSS · ComfyUI 工作流')
        self.root.geometry('700x445')
        self.root.resizable(False, False)
        self.child = self.lease = self.log = None
        self.deadline = 0
        self.ready = False
        self.pending_workflow = None
        self.low_memory = tk.BooleanVar(value=True)
        self.active_low_memory = self.active_wai = False
        self.wai_watchdog = self.wai_watchdog_log = None
        self.output_dir = None
        self.output_dir_error = None
        try:
            self.output_dir = base.read_output_directory()
        except Exception as exc:
            self.output_dir_error = str(exc)
        self.output_display = tk.StringVar(value=self.output_description())
        self.status = tk.StringVar(value='未启动')
        tk.Label(self.root, text='本地 MOSS · ComfyUI 工作流',
                 font=('Microsoft YaHei UI', 15, 'bold')).pack(pady=(18, 8))
        tk.Label(self.root, textvariable=self.status, wraplength=600).pack(pady=4)
        row = tk.Frame(self.root); row.pack(pady=12)
        tk.Button(row, text='启动并打开工作流', command=self.start, width=20).pack(side='left', padx=5)
        tk.Button(row, text='打开界面', command=self.open_ui, width=12).pack(side='left', padx=5)
        tk.Button(row, text='停止本实例', command=self.stop, width=12).pack(side='left', padx=5)
        tk.Button(self.root, text='打开 MOSS 文生图 → Qwen 连续微调',
                  command=self.start, width=36).pack(pady=(0, 12))
        row = tk.Frame(self.root); row.pack(pady=(0, 10))
        tk.Button(row, text='打开工作流文件夹', command=lambda: os.startfile(HERE), width=18).pack(side='left', padx=5)
        tk.Button(row, text='打开输出文件夹', command=self.open_output, width=18).pack(side='left', padx=5)
        tk.Button(row, text='选择保存位置', command=self.choose_output, width=18).pack(side='left', padx=5)
        tk.Button(self.root, text='打开离线提示词助手',
                  command=self.open_prompt_helper, width=36).pack(pady=(0, 8))
        tk.Label(self.root, textvariable=self.output_display, wraplength=650, justify='left', fg='#555').pack(pady=(0, 8))
        tk.Label(self.root, text='保留本窗口直至用完；关闭窗口会停止本实例。', fg='#555').pack()
        # The inherited safe cleanup code controls this widget's state.
        self.low_memory_checkbox = tk.Checkbutton(self.root, text='低内存保护已启用',
                                                   variable=self.low_memory, state='disabled')
        self.low_memory_checkbox.pack(pady=(4, 0))
        self.root.protocol('WM_DELETE_WINDOW', self.close)

    def open_prompt_helper(self):
        helper = PROMPT_HELPER
        if not helper.is_file():
            selected = filedialog.askopenfilename(
                parent=self.root, title='选择你已有的离线提示词助手 HTML',
                filetypes=[('HTML 文件', '*.html *.htm')],
            )
            if not selected:
                return
            helper = Path(selected)
        if helper.suffix.lower() not in {'.html', '.htm'} or not helper.is_file():
            messagebox.showerror('打开失败', '请选择本机已有的 HTML 文件。', parent=self.root)
            return
        try:
            opened = webbrowser.open_new_tab(helper.resolve(strict=True).as_uri())
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            messagebox.showerror('打开失败', '请在文件资源管理器中打开该 HTML。', parent=self.root)

    def start(self, workflow=None):
        if not (self.child and self.child.poll() is None):
            missing = [name for folder, names in REQUIRED_MODELS.items() for name in names
                       if not (base.MODELS / folder / name).is_file()]
            if (base.WORKSPACE / 'style-profile.enabled').is_file():
                missing.extend(name for name in STYLE_MODELS if not (base.MODELS / 'loras' / name).is_file())
            if missing:
                messagebox.showerror('模型未就绪', '按 README 准备缺失权重：\n' + '\n'.join(missing))
                return
        if not (self.child and self.child.poll() is None) and not port_free():
            messagebox.showerror('启动失败', '端口 19922 已被占用；不会停止其他程序。')
            return
        return super().start('wai_combined')

    def open_ui(self, workflow=None):
        if self.child and self.child.poll() is None and self.ready:
            address = base.URL + ('/?template=moss_qwen&source=moss_local' if workflow else '')
            webbrowser.open_new_tab(address)
        else:
            messagebox.showinfo('提示', '请先启动本实例。')

    def poll(self):
        super().poll()
        if self.ready:
            self.status.set('已就绪。MOSS 文生图，Qwen 图生图和连续微调。')

    def monitor(self):
        super().monitor()
        if not self.child and self.status.get().startswith('资源保护已停止'):
            self.status.set('资源保护已停止 MOSS 实例，请释放内存后重试。')

    def cleanup(self):
        super().cleanup()
        self.low_memory.set(True)
        self.low_memory_checkbox.configure(state='disabled')

if __name__ == '__main__':
    App().root.mainloop()
