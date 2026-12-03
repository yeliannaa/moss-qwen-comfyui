# 提示词示例

**MOSS 文生图。** 先写主体、动作和构图，再写环境与光线。将愿意让模型决定的细节留白。

> A ginger cat curled up on a stack of knitted sweaters, beside a secondhand shop window. Afternoon light picks out the cat's fur and the loops of yarn. The shelves in the background are softly out of focus.

**MOSS 图生图。** 把想保留的主体、构图和色彩加进该分支的正向词，再按需要加入新的画面描述。底图配合较小的重绘幅度，通常会保留更多结构。

**Qwen 微调。** 指明编辑对象和希望保留的元素，一次先试一项。若启用了参考 A 或 B，可以用图序在提示词里区分底图和参考。

> Change the knitted blanket to pale blue. Preserve the cat, the camera angle, the shelves, and the warm afternoon light.
