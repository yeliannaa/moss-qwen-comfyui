# MOSS + Qwen 本地生图工作流

在 Windows 上从空目录搭建一套 ComfyUI。用 MOSS 生成底图或做图生图，选中的结果可接入 Qwen-Image 2.1 按指令连续微调。三个分支用同一张画布和同一个启动窗口。

| 分支 | 输入 | 用法 |
| --- | --- | --- |
| MOSS 文生图 | 正向、负向提示词与画幅 | 生成后保存，并把单张结果接入 Qwen 微调底图 |
| MOSS 图生图 | 上传或选择一张底图，填写独立的正向和负向提示词 | 可选原尺寸、75% 或 50%。完成后按面板按钮将结果用于下一轮 |
| Qwen 微调 | 底图与编辑指令，可选参考 A、参考 B | 完成后可继续编辑，也可在底图节点选回较早版本 |

## 成图示例

| 山间野餐 | 复古室内 | 水墨湖面 |
| --- | --- | --- |
| [![山间野餐](docs/gallery/01-mountain-picnic.webp)](docs/gallery/01-mountain-picnic.webp) | [![复古室内的伏桌人物](docs/gallery/03-retro-room-rest.webp)](docs/gallery/03-retro-room-rest.webp) | [![水墨湖面的人物构图](docs/gallery/07-ink-lake-v3.webp)](docs/gallery/07-ink-lake-v3.webp) |

[查看全部 8 张成图](docs/gallery/README.md)

## 从零安装

1. 准备 Windows x64、支持 CUDA 13.0 的 NVIDIA 显卡驱动，以及普通版 **64 位 CPython 3.13**。原工作流使用过 RTX 4060 8 GB。启动需同时有 **8 GiB 可用物理内存和 8 GiB 系统提交余量**。六份核心模型约 30.5 GiB，建议预留 45 GiB 以上磁盘空间，并给系统下载缓存留空间。[Python 下载](https://www.python.org/downloads/windows/) · [CUDA 兼容性](https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html)
2. 克隆本仓库，或在 GitHub 下载 ZIP 后解压。在仓库根目录打开 PowerShell。把下面的 `D:\MossQwen` 改为你选择的新目录。已有父目录即可，安装程序会创建最后一级目录。

   ```powershell
   py -3.13 -X utf8 .\preflight.py --install-root 'D:\MossQwen'
   py -3.13 -X utf8 .\install.py --target 'D:\MossQwen'
   ```

3. 按 [模型清单](docs/models.md) 将六份核心权重放进安装目录的 `models`。也可在阅读各模型的许可后，把安装命令追加 `--download-core --accept-licenses`，下载器支持断点并核对 SHA-256。已有文件会保留。
4. 运行离线检查。通过后双击 **安装目录里的 `Start-MOSS.cmd`**，点击「启动并打开工作流」。浏览器打开 `127.0.0.1:19922`，保持管理窗口打开。

   ```powershell
   py -3.13 -X utf8 .\install.py --target 'D:\MossQwen' --doctor
   ```

安装命令创建独立的 `.venv`，从官方 PyTorch 源安装 CUDA 轮子，并按内附 ComfyUI 源码和依赖约束安装运行环境。安装中断后可用同一目标重试。手动准备模型时，安装命令可先完成依赖并列出仍缺的模型。只展开运行文件可追加 `--prepare-only`，无需联网或显卡。

## 第一次出图

1. 在画布上保留现成的橘猫示例，点击左下方面板的文生图按钮。首次加载模型会花一些时间。图像保存到管理窗口显示的输出目录。
2. 在 MOSS 图生图底图节点选刚生成的图。填写图生图专用提示词，点击「运行 MOSS 图生图」。可在结果出来后将它设为下一轮底图。
3. 在 Qwen 微调中尝试一项单独改动，例如把针织毯改成浅蓝色，保持猫咪和构图。上传了外部底图时先点「使用所选底图」。使用额外参考图时，上传后勾选对应的参考 A 或参考 B。

画布面板负责按分支提交、排除关闭的 LoRA、选择 Qwen 图像参考与接续结果。首次试跑用面板按钮。需要检查指定模型文件的完整性时，在 `--doctor` 后追加 `--verify-models`。

## 可选配置

- **风格和角色 LoRA**：首次运行只需六份核心模型。将 MOSS 兼容的 LoRA 放进 `models\loras`，在对应节点选择文件并启用。要复用旧配方，可在新目录以 `--style` 安装并准备原有三份 LoRA，强度为鬼针草 0.5、Alba 0.5、Detail 0.4。
- **Qwen Fix1**：按模型清单另装，在微调面板手动开启。它属于 Qwen 分支。
- **提示词辅助**：管理窗口可直接打开内附的 PromptForge 离线助手。也可把 DeepSeek 整理的草稿复制到画布，预览后填入指定分支。见 [提示词与外部工具](docs/prompts.md)。

## 原始工作流

[两份原始 JSON](workflows/original/) 保留了当时保存的节点、参数、提示词、LoRA 选择和图片引用。要试原配方，先按上文准备所需 LoRA 并启动管理器，再把原始 JSON 拖入画布。图片引用需要在新电脑上重新选择。安装器打开的是 [通用模板](workflows/)，只需六份核心权重即可开始。

[给部署代理的任务说明](AGENT_HANDOFF.md) · [验证方式](docs/verify.md) · [第三方来源](THIRD_PARTY.md)
