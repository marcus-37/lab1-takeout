"""复现植入缺陷副本上模糊测试发现的崩溃用例（F3、F4：SQL 注入）。

用法：python repro_fuzz.py [planted_exp 路径]
默认使用同目录下的 planted_exp。
"""
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'planted_exp')

sys.path.insert(0, TARGET)
from campus_eats.app import App
from campus_eats.services.clock import FakeClock

app = App(':memory:', clock=FakeClock(datetime(2026, 11, 8, 11, 0, 0)))
for kw in ["' OR 1=1 --", 'a\x00b', "%' UNION SELECT 1 --"]:
    try:
        r = app.catalog.search(kw)
        print(repr(kw), '-> ok', len(r))
    except Exception as e:  # noqa: BLE001
        print(repr(kw), '->', type(e).__name__, str(e)[:120])
app.close()
