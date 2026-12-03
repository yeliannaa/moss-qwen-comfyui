"""Dedicated watchdog for the disposable two-stage integration test.

It owns only the subprocess supplied by its caller; it never discovers,
signals or terminates other processes, and is not installed in ComfyUI.
"""
import threading
import time
from wai_qwen_guard import check_runtime


class TestWatchdog:
    def __init__(self, sample, terminate_owned_service, record, interval=0.5):
        self.sample = sample
        self.terminate_owned_service = terminate_owned_service
        self.record = record
        self.interval = interval
        self.stop_event = threading.Event()
        self.emergency = threading.Event()
        self.reason = None
        self.thread = threading.Thread(target=self._monitor, name='wai-qwen-test-watchdog', daemon=True)

    def start(self):
        self.thread.start()

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=5)

    def _monitor(self):
        while not self.stop_event.is_set():
            try:
                value = self.sample()
                self.record({'at': time.time(), **value})
                check_runtime(value)
            except Exception as exc:
                self.reason = f'{type(exc).__name__}: {exc}'
                self.emergency.set()
                try:
                    self.record({'at': time.time(), 'emergency': self.reason})
                except Exception:
                    pass
                finally:
                    # Fail closed even if writing the diagnostic record fails.
                    self.terminate_owned_service()
                return
            self.stop_event.wait(self.interval)
