# 提示词示例

**MOSS 文生图。** 先写主体、动作和构图，再写环境与光线。将愿意让模型决定的细节留白。

> A ginger cat curled up on a stack of knitted sweaters, beside a secondhand shop window. Afternoon light picks out the cat's fur and the loops of yarn. The shelves in the background are softly out of focus.

**MOSS 图生图。** 把想保留的主体、构图和色彩加进该分支的正向词，再按需要加入新的画面描述。底图配合较小的重绘幅度，通常会保留更多结构。

**Qwen 微调。** 指明编辑对象和希望保留的元素，一次先试一项。若启用了参考 A 或 B，可以用图序在提示词里区分底图和参考。

> Change the knitted blanket to pale blue. Preserve the cat, the camera angle, the shelves, and the warm afternoon light.

## 使用离线提示词助手

1. 在 `Start-MOSS.cmd` 打开的管理窗口点「打开离线提示词助手」，即可在浏览器打开内附的 PromptForge。
2. 在浏览器整理主体、动作、场景、构图和光照，检查草稿后手动复制。
3. 在 ComfyUI 左下角展开「提示词助手（粘贴并预览）」。选择 MOSS 文生图、MOSS 图生图或 Qwen 微调，核对预览后点「确认填入」。随后使用对应分支的运行按钮。

页面是随安装包提供的单文件 HTML。选词和草稿整理在本地浏览器中完成。画布通过手动粘贴接收文字。

## 用 DeepSeek 整理草稿

在独立的 DeepSeek 会话中整理描述，然后走同一套粘贴、预览和填入流程。例如把下文交给 DeepSeek，再附上自己的画面描述。

> 将我的描述整理为一段适合 MOSS 的英文提示词。保留角色、动作、服装类别、镜头和画幅。先写主体与环境的关系，再写光源方向、布料和明显的小道具。原文没指定的角色特征由我补充。只输出可复制的草稿。

已有 `deepseek-qq-purge` 本机技能的用户，可按其宿主和版本说明核验独立的 Harness bundle。普通会话和 QQ 预设使用各自的插件包。插件由对应的 DeepSeek Harness 加载，保留该宿主的审批、沙箱和工具权限。MOSS 与 DeepSeek 之间仍通过手动复制传递草稿。
