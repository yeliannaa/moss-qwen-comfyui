"""Admission middleware used only by the new WAI-specific service process."""
import asyncio
from aiohttp import web
from wai_qwen_guard import GIB, require_wai_capacity


def make_prompt_guard(snapshot, queue_empty=lambda: True, style_validator=None):
    # Hold the lock until downstream validation and actual enqueue complete:
    # otherwise two POSTs can both see an empty queue before either is added.
    prompt_lock = asyncio.Lock()

    @web.middleware
    async def guard(request, handler):
        if request.method == 'POST' and request.path in ('/prompt', '/api/prompt'):
            async with prompt_lock:
                try:
                    require_wai_capacity(snapshot())
                    if not queue_empty():
                        raise RuntimeError('当前已有生图任务，请等待完成后再提交。')
                except Exception as exc:
                    return web.json_response({'error': {'type': 'resource_guard', 'message': str(exc),
                                                         'details': '', 'extra_info': {}},
                                              'node_errors': {}}, status=400)
                if style_validator is not None:
                    try:
                        payload = await request.json()
                        verification = await asyncio.to_thread(style_validator, payload)
                        # Hashing can take time; recheck immediately before
                        # handing the request to Comfy's validation/enqueue.
                        require_wai_capacity(snapshot())
                        if not queue_empty():
                            raise RuntimeError('当前已有生图任务，请等待完成后再提交。')
                        if verification:
                            request['wai_scoped_style_verified'] = verification
                    except Exception:
                        return web.json_response({'error': {'type': 'wai_style_unavailable',
                            'message': '画风校验失败或资源不足，任务未提交；请检查权重、接线及可用内存。',
                            'details': '', 'extra_info': {}}, 'node_errors': {}}, status=400)
                return await handler(request)
        return await handler(request)
    return guard
