"""Serve one fixed frontend extension for this isolated ComfyUI instance."""
from pathlib import Path
import importlib.util
import json
import os
from aiohttp import web

EXTENSION_PATH = '/extensions/qwen_local/combined_handoff.js'
EXTENSION_FILE = Path(__file__).resolve().parent / 'workflow_handoff.js'
FIX1_MODULE_PATH = '/extensions/qwen_local/workflow_fix1.js'
FIX1_MODULE_FILE = Path(__file__).resolve().parent / 'workflow_fix1.js'
POSE_MODULE_PATH = '/extensions/qwen_local/pose_reference_helper.js'
POSE_MODULE_FILE = Path(__file__).resolve().parent / 'pose_reference_helper.js'
STYLE_MODULE_PATH = '/extensions/qwen_local/workflow_wai_style.js'
STYLE_MODULE_FILE = Path(__file__).resolve().parent / 'workflow_wai_style.js'
MOSS_LORA_MODULE_PATH = '/extensions/qwen_local/moss_optional_loras.js'
MOSS_LORA_MODULE_FILE = Path(__file__).resolve().parent / 'moss_optional_loras.js'
MEMORY_API_PATHS = ('/qwen-local/memory', '/api/qwen-local/memory')
memory_spec = importlib.util.spec_from_file_location('qwen_local_memory_readonly',
    Path(__file__).resolve().parent / 'workflow_memory.py')
memory_module = importlib.util.module_from_spec(memory_spec)
memory_spec.loader.exec_module(memory_module)


@web.middleware
async def workflow_handoff_middleware(request, handler):
    if request.method == 'GET' and request.path in MEMORY_API_PATHS:
        try:
            return web.json_response(memory_module.snapshot(), headers={'Cache-Control':'no-store'})
        except (OSError, ValueError):
            return web.json_response({'error':'memory_status_unavailable'}, status=503,
                                     headers={'Cache-Control':'no-store'})
    if request.method == 'GET' and request.path == EXTENSION_PATH:
        return web.FileResponse(EXTENSION_FILE)
    if request.method == 'GET' and request.path == FIX1_MODULE_PATH:
        return web.FileResponse(FIX1_MODULE_FILE)
    if request.method == 'GET' and request.path == POSE_MODULE_PATH:
        return web.FileResponse(POSE_MODULE_FILE)
    if request.method == 'GET' and request.path == MOSS_LORA_MODULE_PATH:
        return web.FileResponse(MOSS_LORA_MODULE_FILE)
    if request.method == 'GET' and request.path == STYLE_MODULE_PATH and os.environ.get('QWEN_VIS_WAI_RECORDS') == '1':
        return web.FileResponse(STYLE_MODULE_FILE)
    response = await handler(request)
    if request.method == 'GET' and request.path in ('/extensions', '/api/extensions') and response.status == 200:
        try:
            items = json.loads(response.text)
            if isinstance(items, list) and EXTENSION_PATH not in items:
                items.append(EXTENSION_PATH)
                return web.json_response(items)
        except (AttributeError, ValueError, TypeError):
            pass
    return response
