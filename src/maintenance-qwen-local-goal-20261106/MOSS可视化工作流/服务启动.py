"""Attach per-submission checks to this isolated ComfyUI process only."""
import ctypes
import importlib.util
import os
import runpy
import sys

root, deps, legacy, training, main = sys.argv[1:6]
sys.path[:0] = [root, deps, legacy, training]
sys.argv = sys.argv[5:]

spec = importlib.util.spec_from_file_location('local_qwen_resource_lease', os.environ['QWEN_VIS_LEASE_MODULE'])
lease_module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = lease_module
spec.loader.exec_module(lease_module)
lease = lease_module.ResourceLease()
lease.token = os.environ['QWEN_VIS_LEASE_TOKEN'].encode('ascii')
lease.file_id = tuple(int(x) for x in os.environ['QWEN_VIS_LEASE_ID'].split(','))


class MemoryStatus(ctypes.Structure):
    _fields_ = [('length', ctypes.c_ulong), ('load', ctypes.c_ulong)] + [
        (name, ctypes.c_ulonglong) for name in
        ('total', 'available', 'pageTotal', 'pageAvailable', 'virtualTotal', 'virtualAvailable', 'extended')]


from aiohttp import web
template_spec = importlib.util.spec_from_file_location(
    'local_workflow_templates', os.path.join(os.path.dirname(__file__), 'workflow_templates.py'))
template_module = importlib.util.module_from_spec(template_spec)
template_spec.loader.exec_module(template_module)
handoff_spec = importlib.util.spec_from_file_location(
    'local_workflow_handoff', os.path.join(os.path.dirname(__file__), 'workflow_handoff.py'))
handoff_module = importlib.util.module_from_spec(handoff_spec)
handoff_spec.loader.exec_module(handoff_module)
original_init = web.Application.__init__


def guarded_init(self, *args, **kwargs):
    original_init(self, *args, **kwargs)

    @web.middleware
    async def prompt_guard(request, handler):
        if request.method == 'POST' and request.path in ('/prompt', '/api/prompt'):
            try:
                lease.assert_owned()
                status = MemoryStatus()
                status.length = ctypes.sizeof(status)
                if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) or status.available < 4 * 1024**3:
                    raise RuntimeError('可用内存不足 4 GiB，请先关闭其他程序并重试。')
                import server
                running, pending = server.PromptServer.instance.prompt_queue.get_current_queue_volatile()
                if running or pending:
                    raise RuntimeError('当前已有生图任务，请等待完成后再提交。')
            except Exception as exc:
                return web.json_response({'error': {'type': 'resource_guard', 'message': str(exc),
                                         'details': '', 'extra_info': {}}, 'node_errors': {}}, status=400)
        return await handler(request)

    self.middlewares.insert(0, prompt_guard)
    self.middlewares.insert(0, template_module.workflow_template_middleware)
    self.middlewares.insert(0, handoff_module.workflow_handoff_middleware)
    if os.environ.get('QWEN_VIS_WAI_RECORDS') == '1':
        # Only the WAI-specific boot sets this flag. Existing Qwen services
        # do not load the recorder or change their output behavior.
        import folder_paths
        import server
        records_spec = importlib.util.spec_from_file_location(
            'wai_run_records', os.path.join(os.path.dirname(__file__), 'wai_run_records.py'))
        records_module = importlib.util.module_from_spec(records_spec)
        records_spec.loader.exec_module(records_module)
        recorder = records_module.WaiRecorder(
            folder_paths.get_output_directory,
            lambda prompt_id: server.PromptServer.instance.prompt_queue.get_history(prompt_id=prompt_id))
        self.middlewares.insert(0, records_module.make_record_middleware(recorder))

        async def close_recorder(_app):
            recorder.close()
        self.on_cleanup.append(close_recorder)


web.Application.__init__ = guarded_init
runpy.run_path(main, run_name='__main__')
