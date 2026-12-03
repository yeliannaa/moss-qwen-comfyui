/* Pure API-graph transformation for the optional Fix1 editing branch.
 * The workflow canvas itself is left unchanged.  Call only for target 108,
 * after applying the optional reference-image selection to `wrapper`.
 */
export function applyOptionalFix1(wrapper, enabled) {
  const output = wrapper?.output;
  const sampler = output?.['106'];
  const base = output?.['1'];
  const fix = output?.['36'];
  const link = (value, id) => Array.isArray(value) && value.length === 2 && String(value[0]) === id && value[1] === 0;
  if (sampler?.class_type !== 'KSampler' || base?.class_type !== 'UNETLoader' ||
      !link(sampler?.inputs?.model, '1')) {
    throw Error('微调模型接线已更改，请检查工作流后重试。');
  }
  if (!enabled) return wrapper;
  if (fix?.class_type !== 'LoraLoaderModelOnly' || !link(fix?.inputs?.model, '1') ||
      fix?.inputs?.lora_name !== 'qwen-image-2.1-fix-1.0-comfy.safetensors' ||
      typeof fix?.inputs?.strength_model !== 'number' || !Number.isFinite(fix.inputs.strength_model) ||
      fix.inputs.strength_model === 0) {
    throw Error('Fix1 节点、权重或强度不符合要求，请检查后重试。');
  }
  return {...wrapper, output:{...output, '106':{...sampler, inputs:{...sampler.inputs, model:['36', 0]}}}};
}
