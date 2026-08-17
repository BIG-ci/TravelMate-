"""让 pytest 能 import backend 包（把项目根目录加入 sys.path）。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Windows 下 Python 默认用 GBK 写 stdout，导致中文报告在 UTF-8 终端里乱码；强制 UTF-8
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")
