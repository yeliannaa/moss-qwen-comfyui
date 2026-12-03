const slots = ['213', '214', '215', '216'];
const samplers = ['6', '222'];
const from = (link, id) => Array.isArray(link) && link.length === 2 &&
  String(link[0]) === id && link[1] === 0;

export function bypassDisabledMossLoras(wrapper, samplerId) {
  const graph = wrapper?.output;
  if (graph?.['210']?.class_type !== 'UNETLoader' || !samplers.includes(samplerId))
    throw Error('找不到此分支的 MOSS 底模，请重新打开模板。');
  if (graph[samplerId]?.class_type !== 'KSampler' || !from(graph[samplerId]?.inputs?.model, '216'))
    throw Error('MOSS 采样器的模型接线已更改，请检查模板。');
  const output = {...graph};
  let previous = '210';
  let selected = previous;
  for (const id of slots) {
    const node = graph[id];
    if (node?.class_type !== 'LoraLoaderModelOnly' || !from(node.inputs?.model, previous) ||
        !Number.isFinite(node.inputs?.strength_model))
      throw Error('MOSS LoRA 链已改变，请检查节点、强度和接线。');
    if (node.inputs.strength_model === 0) {
      delete output[id];
    } else {
      if (typeof node.inputs.lora_name !== 'string' || !node.inputs.lora_name.trim())
        throw Error('请为已启用的 MOSS LoRA 槽选择模型文件。');
      output[id] = {...node, inputs:{...node.inputs, model:[selected, 0]}};
      selected = id;
    }
    previous = id;
  }
  for (const id of samplers) {
    const sampler = graph[id];
    if (from(sampler?.inputs?.model, '216'))
      output[id] = {...sampler, inputs:{...sampler.inputs, model:[selected, 0]}};
  }
  return {...wrapper, output};
}
