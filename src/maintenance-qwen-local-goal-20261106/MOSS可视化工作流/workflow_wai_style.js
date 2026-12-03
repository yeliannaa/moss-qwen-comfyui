/* Pure API-graph transformation for the opt-in, scoped WAI OFT candidate.
 * An ordinary WAI run returns the original graph without loading an adapter.
 * The style branch cannot reach SaveImage until ScopedOftVerify succeeds.
 */
export function applyScopedWaiStyle(wrapper, enabled) {
  if (!enabled) return wrapper;
  const output = wrapper?.output;
  const checkpoint = output?.['201'], sampler = output?.['6'];
  const decoder = output?.['7'], save = output?.['8'];
  const link = (value, id, slot=0) => Array.isArray(value) && value.length === 2 &&
    String(value[0]) === id && value[1] === slot;
  if (checkpoint?.class_type !== 'CheckpointLoaderSimple' ||
      checkpoint?.inputs?.ckpt_name !== 'waiIllustriousSDXL_v170.safetensors' ||
      sampler?.class_type !== 'KSampler' || !link(sampler?.inputs?.model, '201') ||
      decoder?.class_type !== 'VAEDecode' || !link(decoder?.inputs?.samples, '6') ||
      save?.class_type !== 'SaveImage' || !link(save?.inputs?.images, '7'))
    throw Error('WAI 模型或采样接线已更改，无法安全启用画风。');
  if (['990001','990002','990003'].some(id => Object.prototype.hasOwnProperty.call(output, id)))
    throw Error('画风节点编号冲突，请重新打开 WAI 工作流。');
  return {...wrapper, output:{
    ...output,
    '990001':{class_type:'LoraLoaderModelOnly', inputs:{model:['201',0],
                lora_name:'chen-bin-oft.safetensors', strength_model:0.35}},
    '990002':{class_type:'ScopedOftInstall', inputs:{model:['990001',0]}},
    '990003':{class_type:'ScopedOftVerify', inputs:{samples:['6',0], audit:['990002',1]}},
    '6':{...sampler, inputs:{...sampler.inputs, model:['990002',0]}},
    '7':{...decoder, inputs:{...decoder.inputs, samples:['990003',0]}},
  }};
}
