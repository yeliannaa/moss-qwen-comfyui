"""WAI-only, local, atomic run records without reading input image content.

Records are written beneath the configured ComfyUI output directory.  A
background thread observes only the server's own queue history: the browser
may be closed without losing the completion event.  No QQ/Harness source is
accessed.  Only selected graph inputs are retained; extra_data is never saved.
"""
import json
import math
import os
from pathlib import Path
import re
import tempfile
import threading
import time
import uuid

from aiohttp import web

FIELDS = {
    'CheckpointLoaderSimple': {'ckpt_name'},
    'UNETLoader': {'unet_name', 'weight_dtype'},
    'CLIPLoader': {'clip_name', 'type', 'device'},
    'VAELoader': {'vae_name'},
    'LoraLoader': {'model', 'clip', 'lora_name', 'strength_model', 'strength_clip'},
    'LoraLoaderModelOnly': {'model', 'lora_name', 'strength_model'},
    'ScopedOftInstall': {'model'},
    'ScopedOftVerify': {'samples', 'audit'},
    'CLIPTextEncode': {'text', 'clip'},
    'TextEncodeQwenImage21': {'prompt', 'negative_prompt', 'resolution', 'clip', 'vae',
                              'images.image_1', 'images.image_2', 'images.image_3'},
    'EmptyLatentImage': {'width', 'height', 'batch_size'},
    'EmptyFlux2LatentImage': {'width', 'height', 'batch_size'},
    'KSampler': {'seed', 'steps', 'cfg', 'sampler_name', 'scheduler', 'denoise',
                 'model', 'positive', 'negative', 'latent_image'},
    'LoadImage': {'image'}, 'LoadImageOutput': {'image'},
    'VAEEncode': {'pixels', 'vae'}, 'VAEDecode': {'samples', 'vae'},
    'ImageScaleBy': {'image', 'upscale_method', 'scale_by'},
    'SaveImage': {'images', 'filename_prefix'},
    'APG': {'model', 'eta', 'norm_threshold', 'momentum'},
    'FreSca': {'model', 'scale_low', 'scale_high', 'freq_cutoff'},
    'FixAuthorPatchObserver': {'model'},
}
_SECRET = re.compile(r'(?i)(\b(?:sk-(?:proj-)?|bearer\s+)[a-z0-9_\-]{12,})')
_ASSIGNED_SECRET = re.compile(r'(?i)(\b(?:api[_-]?key|access[_-]?token|password|secret)\s*[:=]\s*)[^\s,;]+')


def clean_text(value):
    value = _SECRET.sub('[REDACTED]', value)
    return _ASSIGNED_SECRET.sub(r'\1[REDACTED]', value)


def _safe_value(name, value, graph):
    # ComfyUI graph links always point to a node ID and integer output slot.
    if isinstance(value, list) and len(value) == 2 and str(value[0]) in graph and isinstance(value[1], int):
        return [str(value[0]), value[1]]
    if isinstance(value, bool) or isinstance(value, (int, float)) or value is None:
        return value
    if isinstance(value, str):
        # Image inputs are references only, never data URLs, blobs or bytes.
        if name == 'image' and (value.lower().startswith('data:') or len(value) > 4096):
            return '[image data omitted]'
        return clean_text(value)
    return '[non-scalar omitted]'


def _graph_link(value, graph):
    """Only expose a graph link, never a pixel tensor, inline image or path."""
    return (isinstance(value, list) and len(value) == 2 and
            isinstance(value[0], str) and value[0] in graph and
            type(value[1]) is int and value[1] >= 0)


def _safe_record_field(kind, key, value, graph):
    # For image-bearing fields do not copy arbitrary strings/tensors/URLs, even
    # in malformed requests. The rest of the recorder keeps its existing policy.
    if kind == 'VAEEncode':
        return _graph_link(value, graph)
    if kind == 'ImageScaleBy':
        if key == 'image':
            return _graph_link(value, graph)
        if key == 'upscale_method':
            return isinstance(value, str) and value in (
                'nearest-exact', 'bilinear', 'area', 'bicubic', 'lanczos')
        if key == 'scale_by':
            return type(value) in (int, float) and 0.01 <= value <= 8.0 and math.isfinite(value)
        return False
    return True


def summarize_graph(payload):
    graph = payload.get('prompt', {}) if isinstance(payload, dict) else {}
    if not isinstance(graph, dict):
        raise ValueError('invalid prompt graph')
    targets = payload.get('partial_execution_targets') or [node for node in ('8', '108') if node in graph]
    if not isinstance(targets, list) or not targets:
        raise ValueError('cannot identify execution targets')
    targets = [str(target) for target in targets]
    if any(target not in ('8', '108', '224') or target not in graph for target in targets):
        raise ValueError('unsupported WAI workflow output target')
    visited, stack = set(), list(targets)
    while stack:
        key = stack.pop()
        if key in visited:
            continue
        visited.add(key)
        node = graph.get(key)
        if not isinstance(node, dict):
            raise ValueError('missing linked graph node')
        inputs = node.get('inputs', {})
        if not isinstance(inputs, dict):
            raise ValueError('invalid graph inputs')
        for value in inputs.values():
            if isinstance(value, list) and len(value) == 2 and str(value[0]) in graph and isinstance(value[1], int):
                stack.append(str(value[0]))
    nodes = {}
    for node_id in sorted(visited):
        node = graph[node_id]
        kind = node.get('class_type')
        inputs = node.get('inputs', {})
        permitted = FIELDS.get(kind, set())
        nodes[node_id] = {'class_type': kind,
                          'inputs': {key: _safe_value(key, value, graph)
                                     for key, value in inputs.items() if key in permitted and
                                     _safe_record_field(kind, key, value, graph)}}
    stages = {'8': 'moss_text_to_image', '108': 'qwen_edit', '224': 'moss_img2img'}
    return {'targets': targets, 'stage': stages[targets[0]] if len(targets) == 1 else 'multiple', 'nodes': nodes}


def validated_output(root, image):
    if not isinstance(image, dict) or image.get('type') != 'output':
        raise ValueError('invalid output type')
    filename, sub = image.get('filename'), image.get('subfolder', '')
    if not isinstance(filename, str) or not filename or any(c in filename for c in ('/', '\\', '\x00')) or filename in ('.', '..'):
        raise ValueError('invalid output filename')
    if not isinstance(sub, str) or sub.startswith('/') or '\\' in sub or '\x00' in sub or any(p in ('.', '..') for p in sub.split('/') if p):
        raise ValueError('invalid output subfolder')
    relative = '/'.join(part for part in (sub.strip('/'), filename) if part)
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError('output outside selected output folder')
    if not path.is_file():
        raise ValueError('recorded output file is missing')
    return {'type': 'output', 'relative': relative}


class WaiRecorder:
    def __init__(self, root_provider, history_provider, interval=.5):
        self.root_provider, self.history_provider, self.interval = root_provider, history_provider, interval
        self.lock = threading.RLock()
        self.records, self.job_to_record, self.failures = {}, {}, {}
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._poll, name='wai-run-records', daemon=True)
        self.thread.start()

    def _directory(self):
        root = Path(self.root_provider()).resolve(strict=True)
        if not root.is_dir():
            raise OSError('selected output directory is unavailable')
        directory = root / '.moss-run-records'
        if directory.is_symlink() or (hasattr(directory, 'is_junction') and directory.is_junction()):
            raise OSError('record directory must not be a link')
        directory.mkdir(exist_ok=True)
        if not directory.resolve(strict=True).is_relative_to(root):
            raise OSError('record directory outside output folder')
        return root, directory

    def _write(self, record):
        root, directory = self._directory()
        if str(root) != record['output_root']:
            raise OSError('selected output directory changed during a run')
        destination = directory/(record['record_id']+'.json')
        if destination.is_symlink() or (hasattr(destination, 'is_junction') and destination.is_junction()):
            raise OSError('record destination must not be a link')
        temp = None
        try:
            with tempfile.NamedTemporaryFile('w', encoding='utf8', dir=directory,
                                             prefix='.wai-record-', suffix='.tmp', delete=False) as file:
                temp = Path(file.name)
                json.dump(record, file, ensure_ascii=False, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temp, destination)
        finally:
            if temp is not None and temp.exists():
                temp.unlink()

    def reserve(self, payload):
        summary = summarize_graph(payload)
        root, _ = self._directory()
        record = {'record_id': uuid.uuid4().hex, 'prompt_id': None, 'state': 'submitting',
                  'created_unix': time.time(), 'output_root': str(root),
                  'request': summary, 'outputs': []}
        with self.lock:
            self._write(record)  # fail closed before queue submission
            self.records[record['record_id']] = record
        return record['record_id']

    def update(self, record_id, **fields):
        with self.lock:
            record = self.records[record_id]
            record.update(fields)
            try:
                self._write(record)
                self.failures.pop(record_id, None)
                return True
            except Exception as exc:
                self.failures[record_id] = type(exc).__name__
                return False

    def bind(self, record_id, prompt_id, verified_style=None):
        prompt_id = str(uuid.UUID(prompt_id))
        with self.lock:
            previous = self.job_to_record.get(prompt_id)
            if previous is not None and previous != record_id:
                # Never attach two jobs to one record or claim that either
                # duplicate execution was recorded correctly.
                for duplicate in (previous, record_id):
                    self.records[duplicate].update(state='record_failed', error='DuplicatePromptId')
                    try:
                        self._write(self.records[duplicate])
                    except Exception:
                        pass
                    self.failures[duplicate] = 'DuplicatePromptId'
                return False
            self.job_to_record[prompt_id] = record_id
            values = {'prompt_id': prompt_id, 'state': 'queued'}
            if verified_style is not None:
                values['verified_style'] = verified_style
            return self.update(record_id, **values)

    def status(self, prompt_id):
        prompt_id = str(uuid.UUID(prompt_id))
        with self.lock:
            record_id = self.job_to_record.get(prompt_id)
            if record_id is None:
                return {'state': 'unknown'}
            if record_id in self.failures:
                return {'state': 'record_failed', 'error': self.failures[record_id]}
            record = self.records[record_id]
            return {'state': record['state'], 'record_id': record_id,
                    'relative_record_path': '.moss-run-records/'+record_id+'.json'}

    def poll_once(self):
        with self.lock:
            jobs = [(job, rid) for job, rid in self.job_to_record.items()
                    if self.records[rid]['state'] == 'queued' and self.failures.get(rid) != 'DuplicatePromptId']
        for prompt_id, record_id in jobs:
            try:
                history = self.history_provider(prompt_id)
                entry = history.get(prompt_id) if isinstance(history, dict) else None
                if not isinstance(entry, dict):
                    continue
                status = entry.get('status', {})
                if status.get('status_str') == 'error':
                    messages = status.get('messages', [])
                    interrupted = any(isinstance(message, (list, tuple)) and message and
                                      message[0] == 'execution_interrupted' for message in messages)
                    self.update(record_id, state='interrupted' if interrupted else 'failed', finished_unix=time.time())
                    continue
                if status.get('status_str') != 'success' or not status.get('completed'):
                    continue
                with self.lock:
                    targets = self.records[record_id]['request']['targets']
                    root = Path(self.records[record_id]['output_root'])
                outputs = []
                for target in targets:
                    values = entry.get('outputs', {}).get(target, {}).get('images', [])
                    if not values:
                        raise ValueError('successful task has no target image')
                    outputs.extend(validated_output(root, image) for image in values)
                self.update(record_id, state='success', outputs=outputs, finished_unix=time.time())
            except Exception as exc:
                with self.lock:
                    self.failures[record_id] = type(exc).__name__

    def _poll(self):
        while not self.stop_event.wait(self.interval):
            self.poll_once()

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=5)
        with self.lock:
            pending = [rid for rid, record in self.records.items() if record['state'] in ('submitting', 'queued')]
        for rid in pending:
            self.update(rid, state='interrupted_or_unknown', finished_unix=time.time())


def make_record_middleware(recorder):
    @web.middleware
    async def middleware(request, handler):
        # Fixed metadata for clients checking whether this running process
        # records the optional img2img scale path; no recorder/user data access.
        if request.method == 'GET' and request.path in (
                '/qwen-local/img2img-record-capabilities',
                '/api/qwen-local/img2img-record-capabilities'):
            return web.json_response({'version': 1, 'vae_encode_links': True,
                                      'image_scale_by_links': True},
                                     headers={'Cache-Control': 'no-store'})
        if request.method == 'GET' and any(request.path.startswith(prefix) for prefix in
                ('/qwen-local/wai-record/', '/api/qwen-local/wai-record/')):
            try:
                prompt_id = request.path.rsplit('/', 1)[-1]
                return web.json_response(recorder.status(prompt_id), headers={'Cache-Control': 'no-store'})
            except (ValueError, TypeError):
                return web.json_response({'state': 'invalid'}, status=400)
        if request.method != 'POST' or request.path not in ('/prompt', '/api/prompt'):
            return await handler(request)
        try:
            payload = await request.json()
            record_id = recorder.reserve(payload)
        except Exception:
            return web.json_response({'error': {'type': 'wai_record_unavailable',
                                     'message': '无法写入运行记录，任务未提交。请检查保存位置及权限。',
                                     'details': '', 'extra_info': {}}, 'node_errors': {}}, status=400)
        try:
            response = await handler(request)
            if response.status != 200:
                if not recorder.update(record_id, state='rejected', finished_unix=time.time()):
                    return web.json_response({'error': {'type': 'wai_record_unavailable',
                        'message': '任务被拒绝，且未能保存失败记录；请检查保存位置及权限。',
                        'details': '', 'extra_info': {}}, 'node_errors': {}}, status=500)
                return response
            body = json.loads(response.body.decode('utf8'))
            prompt_id = body.get('prompt_id')
            if not isinstance(prompt_id, str):
                recorder.update(record_id, state='record_failed', finished_unix=time.time())
                return response
            recorder.bind(record_id, prompt_id, verified_style=request.get('wai_scoped_style_verified'))
            return response
        except Exception:
            recorder.update(record_id, state='failed', finished_unix=time.time())
            raise
    return middleware
