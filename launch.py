"""Open the MOSS manager from an installed runtime directory."""
from pathlib import Path
import runpy
import sys


if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    expected = root / '.venv' / 'Scripts'
    if Path(sys.executable).parent.resolve() != expected.resolve():
        raise SystemExit('请双击安装目录中的 Start-MOSS.cmd，或使用其中的 .venv。')
    manager = root / 'maintenance-qwen-local-goal-20261106' / 'MOSS可视化工作流' / 'launcher.py'
    runpy.run_path(str(manager), run_name='__main__')
