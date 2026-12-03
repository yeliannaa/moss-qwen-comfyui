"""Fail-closed opt-in OFT graph and actual model-path integrity validation."""
import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL_NAME = 'chen-bin-oft.safetensors'
MODEL_PATH = HERE.parent/'wai-chen-bin-lora-20261108'/'isolated-models'/MODEL_NAME
MODEL_SHA256 = 'dec0554e68e08d386e0c633fdd4d2a8ccebd5bb795a7b63751b87f06b26443ec'
NODE_PATH = HERE/'wai-scoped-plugin'/'scoped_oft'/'__init__.py'
NODE_SHA256 = '9ba570db4f4fc0cdb0456d529ced043e79b5e3adf240d62f382a7dc727b75735'


def digest(path):
    checksum = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(4*1024*1024), b''):
            checksum.update(chunk)
    return checksum.hexdigest()


def _link(value, node, output=0):
    return isinstance(value, list) and len(value) == 2 and str(value[0]) == node and value[1] == output


def validate_scoped_style(payload, resolver, model_path=MODEL_PATH, model_sha=MODEL_SHA256,
                          node_path=NODE_PATH, node_sha=NODE_SHA256):
    graph = payload.get('prompt', {}) if isinstance(payload, dict) else {}
    if not isinstance(graph, dict):
        raise ValueError('invalid WAI graph')
    use_style = any(isinstance(node, dict) and
                    (node.get('class_type') in ('ScopedOftInstall', 'ScopedOftVerify') or
                     (node.get('class_type') == 'LoraLoaderModelOnly' and
                      node.get('inputs', {}).get('lora_name') == MODEL_NAME))
                    for node in graph.values())
    if not use_style:
        return False  # no adapter file lookup or hashing on ordinary runs
    targets = [str(x) for x in payload.get('partial_execution_targets', [])]
    if targets != ['8']:
        raise ValueError('OFT is permitted only for the WAI image-generation stage')
    def node(node_id, kind):
        item = graph.get(node_id, {})
        if not isinstance(item, dict) or item.get('class_type') != kind or not isinstance(item.get('inputs'), dict):
            raise ValueError('OFT graph node missing or changed')
        return item['inputs']
    checkpoint = node('201', 'CheckpointLoaderSimple')
    sampler = node('6', 'KSampler')
    decoder = node('7', 'VAEDecode')
    save = node('8', 'SaveImage')
    loader = node('990001', 'LoraLoaderModelOnly')
    install = node('990002', 'ScopedOftInstall')
    verify = node('990003', 'ScopedOftVerify')
    if (checkpoint.get('ckpt_name') != 'waiIllustriousSDXL_v170.safetensors' or
        not _link(loader.get('model'), '201') or loader.get('lora_name') != MODEL_NAME or
        loader.get('strength_model') != 0.35 or not _link(install.get('model'), '990001') or
        not _link(sampler.get('model'), '990002') or not _link(verify.get('samples'), '6') or
        not _link(verify.get('audit'), '990002', 1) or not _link(decoder.get('samples'), '990003') or
        not _link(save.get('images'), '7')):
        raise ValueError('OFT verification chain or fixed strength changed')
    special = {key for key, value in graph.items() if isinstance(value, dict) and
               value.get('class_type') in ('ScopedOftInstall', 'ScopedOftVerify')}
    if special != {'990002', '990003'}:
        raise ValueError('unexpected scoped OFT node')
    resolved = resolver(MODEL_NAME)
    if not resolved or Path(resolved).resolve(strict=True) != Path(model_path).resolve(strict=True):
        raise ValueError('OFT resolves to an unexpected model path')
    if digest(resolved) != model_sha or digest(node_path) != node_sha:
        raise ValueError('OFT model or audit node hash mismatch')
    return {'model': MODEL_NAME, 'model_sha256': model_sha, 'node_sha256': node_sha,
            'strength': 0.35, 'path_resolution': 'verified'}
