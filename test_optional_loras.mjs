import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const moduleSource = await readFile(new URL(
  './src/maintenance-qwen-local-goal-20261106/MOSS可视化工作流/moss_optional_loras.js',
  import.meta.url), 'utf8');
const { bypassDisabledMossLoras } = await import(
  'data:text/javascript;base64,' + Buffer.from(moduleSource).toString('base64'));

function graph(strengths) {
  const ids = ['210', '213', '214', '215', '216'];
  const output = {
    '210': { class_type: 'UNETLoader' },
    '6': { class_type: 'KSampler', inputs: { model: ['216', 0] } },
    '222': { class_type: 'KSampler', inputs: { model: ['216', 0] } },
    '106': { class_type: 'KSampler', inputs: { model: ['1', 0] } },
  };
  for (let i = 1; i < ids.length; i++) {
    const id = ids[i];
    const strength = strengths[i - 1];
    output[id] = { class_type: 'LoraLoaderModelOnly', inputs: {
      model: [ids[i - 1], 0],
      lora_name: strength ? 'fixture-' + id + '.safetensors' : '',
      strength_model: strength,
    } };
  }
  return { output };
}

test('Both MOSS branches can submit on an empty LoRA directory', () => {
  for (const sampler of ['6', '222']) {
    const original = graph([0, 0, 0, 0]);
    const { output } = bypassDisabledMossLoras(original, sampler);
    assert.deepEqual(output[sampler].inputs.model, ['210', 0]);
    assert.equal(output['213'], undefined);
    assert.equal(output['216'], undefined);
    assert.equal(output['106'], original.output['106']);
    assert.deepEqual(original.output[sampler].inputs.model, ['216', 0]);
  }
});

test('Skip gaps while preserving enabled styles and role order', () => {
  const { output } = bypassDisabledMossLoras(graph([0, 0.5, 0, 0.6]), '6');
  assert.deepEqual(output['214'].inputs.model, ['210', 0]);
  assert.deepEqual(output['216'].inputs.model, ['214', 0]);
  assert.deepEqual(output['6'].inputs.model, ['216', 0]);
  assert.equal(output['213'], undefined);
  assert.equal(output['215'], undefined);
});

test('Reject a missing enabled LoRA name and inconsistent model links', () => {
  const request = graph([0.5, 0, 0, 0]);
  request.output['213'].inputs.lora_name = '';
  assert.throws(() => bypassDisabledMossLoras(request, '222'), /选择模型文件/);
  request.output['213'].inputs.model = ['wrong', 0];
  assert.throws(() => bypassDisabledMossLoras(request, '222'), /LoRA 链/);
});
