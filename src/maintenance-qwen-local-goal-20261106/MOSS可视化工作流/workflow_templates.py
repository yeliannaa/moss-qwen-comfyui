"""Serve only the MOSS/Qwen workflow from this isolated instance."""
from pathlib import Path
import json
from aiohttp import web

HERE = Path(__file__).resolve().parent
SOURCE = 'moss_local'
WORKFLOWS = {
    'moss_qwen': HERE / 'MOSS文生图接Qwen连续微调.json',
    'moss_img2img': HERE / 'MOSS文生图接Qwen连续微调-img2img.json',
}

@web.middleware
async def workflow_template_middleware(request, handler):
    if request.method != 'GET':
        return await handler(request)
    for name, file in WORKFLOWS.items():
        if request.path == f'/api/workflow_templates/{SOURCE}/{name}.json':
            try:
                return web.json_response(json.loads(file.read_text(encoding='utf8')))
            except (OSError, ValueError):
                return web.json_response({'error': 'workflow unavailable'}, status=500)
    response = await handler(request)
    if request.path in ('/api/workflow_templates', '/workflow_templates') and response.status == 200:
        try:
            data = json.loads(response.text)
            if isinstance(data, dict):
                data[SOURCE] = list(WORKFLOWS)
                return web.json_response(data)
        except (AttributeError, ValueError, TypeError):
            pass
    return response
