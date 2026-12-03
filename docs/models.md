# 模型文件

将文件放入安装目标下的 `models`。基础版使用下表全部六份文件。文件名、大小、官方 SHA-256 和下载 URL 的机器可读版本见 [model_manifest.json](../model_manifest.json)。

| 分支 | `models` 下的目录 | 文件 |
| --- | --- | --- |
| MOSS SFT INT8 | `diffusion_models` | `moss_image_sft_int8_convrot.safetensors` |
| MOSS 文本编码器 | `text_encoders` | `qwen3.5_9b_int8_convrot.safetensors` |
| MOSS VAE | `vae` | `flux2-vae.safetensors` |
| Qwen-Image 2.1 INT8 | `diffusion_models` | `qwen_image_2.1_int8_convrot.safetensors` |
| Qwen 文本编码器 | `text_encoders` | `qwen3vl_8b_int8_convrot.safetensors` |
| Qwen VAE | `vae` | `qwen_image_2.1_vae_bf16.safetensors` |

下载入口及许可见 [Comfy-Org MOSS 文件](https://huggingface.co/Comfy-Org/MOSS-Image) · [Comfy-Org Qwen 文件](https://huggingface.co/Comfy-Org/Qwen-Image-2.1) · [Qwen Research License](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE)。

安装命令加 `--download-core --accept-licenses` 会下载上表六项。断点文件保留在相应目录，扩展名为 `.part`。站点访问失败时，也可从上游手动下载，再用 `--doctor --verify-models` 验证。

| 可选配置 | 放入 `models/loras` 的文件名 |
| --- | --- |
| 鬼针草 | `chenbin_style_v2_blush_1500step_rank32.safetensors` |
| Alba | `FFF_MOSS-Alba-style-v1.safetensors` |
| Detail | `moss_context_detail_sft_v1.safetensors` |
| Qwen Fix1 | `qwen-image-2.1-fix-1.0-comfy.safetensors` |

可选风格文件需自行准备。同名版本未必相同，按清单匹配 SHA-256。清单中的 Detail 链接是待核实的社区来源线索。使用自选角色 LoRA 时，在 MOSS 角色槽选择适配 MOSS 的文件。
