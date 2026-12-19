"""实验四 模糊测试（Hypothesis 属性测试）探针，用于寻找未捕获异常（崩溃）。

运行：
    python fuzz_probe.py            # 在真实项目上跑
    python fuzz_probe.py --planted  # 在植入缺陷的副本上跑（会产生 ZeroDivisionError 崩溃）
"""

import os
import sys
from datetime import datetime

from hypothesis import HealthCheck, given, settings, strategies as st

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', 'project'))
if '--planted' in sys.argv:
    for _cand in (os.path.abspath(os.path.join(HERE, '..', '..', 'planted_exp')),
                  os.path.join(HERE, 'planted_exp')):
        if os.path.isdir(_cand):
            ROOT = _cand
            break
sys.path.insert(0, ROOT)

from campus_eats.app import App
from campus_eats.models.errors import DomainError
from campus_eats.models.money import yuan_to_fen
from campus_eats.services.clock import FakeClock


def new_app():
    return App(':memory:', clock=FakeClock(datetime(2026, 11, 8, 11, 0, 0)))


SEED = 20261108


@settings(max_examples=800, deadline=None, derandomize=True)
@given(text=st.text(max_size=20))
def test_yuan_to_fen(text):
    """任意字符串输入：只允许返回正整数分值或 DomainError（业务拒绝）。"""
    try:
        value = yuan_to_fen(text)
        assert isinstance(value, int) and value > 0
    except DomainError:
        pass


@settings(max_examples=300, deadline=None, derandomize=True)
@given(keyword=st.text(max_size=20))
def test_search(keyword):
    """任意搜索关键字：只允许返回列表或 DomainError。"""
    app = new_app()
    try:
        result = app.catalog.search(keyword)
        assert isinstance(result, list)
    except DomainError:
        pass
    finally:
        app.close()


if __name__ == '__main__':
    import hypothesis
    print('hypothesis', hypothesis.__version__)
    for fn in (test_yuan_to_fen, test_search):
        try:
            fn()
            print('PASS', fn.__name__)
        except Exception as exc:  # noqa: BLE001
            print('FAIL', fn.__name__, type(exc).__name__, str(exc)[:400])
            for sub in getattr(exc, 'exceptions', []):
                print('   ', type(sub).__name__, str(sub)[:800])
                cause = getattr(sub, '__cause__', None)
                if cause is not None:
                    print('     cause:', type(cause).__name__, str(cause)[:200])
    # 单独构造 app 实例（Hypothesis 不与 fixture 混用）
    app = new_app()

    @settings(max_examples=300, deadline=None, derandomize=True)
    @given(text=st.text(max_size=20))
    def probe_preview(text):
        customer = app.repos.accounts.find_by_phone('13800000001')
        try:
            result = app.orders.preview_submit(customer, text)
            assert isinstance(result, dict)
        except DomainError:
            pass

    try:
        probe_preview()
        print('PASS probe_preview')
    except Exception as exc:  # noqa: BLE001
        print('FAIL probe_preview', type(exc).__name__, str(exc)[:400])

    if '--planted' in sys.argv:
        # 植入缺陷 P2：当日无订单时 average_order_value 除零
        merchant = app.repos.accounts.find_by_phone('13900000001')
        try:
            app.payments.average_order_value(merchant)
            print('PASS probe_planted_divzero (no crash)')
        except Exception as exc:  # noqa: BLE001
            print('CRASH probe_planted_divzero', type(exc).__name__, str(exc)[:200])
        # 植入缺陷 P4：不存在的 rider_id 导致 None 解引用
        try:
            rider = app.dispatch._require_rider(999999)
            online = rider.online
            print('PASS probe_planted_none (no crash)', online)
        except Exception as exc:  # noqa: BLE001
            print('CRASH probe_planted_none', type(exc).__name__, str(exc)[:200])
    app.close()
