"""Add stricter admission solely to a separately launched WAI GUI service.

The original Qwen service startup file and its guards remain unchanged.
"""
from pathlib import Path
import os
import runpy
import sys

HERE = Path(__file__).resolve().parent
if len(sys.argv) < 6:
    raise SystemExit('Missing isolated ComfyUI service arguments')
root, deps, legacy, training = sys.argv[1:5]
sys.path[:0] = [str(HERE), root, deps, legacy, training]
from aiohttp import web
from workflow_memory import snapshot
from wai_service_guard import make_prompt_guard
from wai_style_guard import validate_scoped_style

original_init = web.Application.__init__


def queue_empty():
    import server
    running, pending = server.PromptServer.instance.prompt_queue.get_current_queue_volatile()
    return not running and not pending


def validate_style(payload):
    import folder_paths
    return validate_scoped_style(payload, lambda name: folder_paths.get_full_path('loras', name))


def guarded_init(self, *args, **kwargs):
    original_init(self, *args, **kwargs)
    self.middlewares.insert(0, make_prompt_guard(snapshot, queue_empty, validate_style))


web.Application.__init__ = guarded_init
os.environ['QWEN_VIS_WAI_RECORDS'] = '1'
runpy.run_path(str(HERE/'服务启动.py'), run_name='__main__')
