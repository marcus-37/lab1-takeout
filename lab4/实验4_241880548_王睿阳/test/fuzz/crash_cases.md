# 模糊测试崩溃用例（植入缺陷副本 planted_exp）

测试工具：Hypothesis 6.168.5（Python 属性测试 / 模糊测试库）。
真实项目（修复后）1400+ 次输入未发现崩溃；以下用例在植入缺陷副本上产生了崩溃。

| 编号 | 输入 | 异常 | 位置 | 原因 |
| --- | --- | --- | --- | --- |
| F1 | 当日无订单的商家调用 `payments.average_order_value(merchant)` | `ZeroDivisionError: integer division or modulo by zero` | planted_exp/campus_eats/services/payment_service.py:202 | 除以 0（植入 P2） |
| F2 | `dispatch._require_rider(999999)` 后读取 `.online` | `AttributeError: 'NoneType' object has no attribute 'online'` | planted_exp/campus_eats/services/dispatch_service.py:263 | 空指针解引用（植入 P4） |
| F3 | `catalog.search("a\x00b")` | `ValueError: the query contains a null character` | planted_exp/campus_eats/repositories/catalog.py:122 | 未参数化的 SQL 字符串拼接（植入 P3） |
| F4 | `catalog.search("%' UNION SELECT 1 --")` | `sqlite3.OperationalError: SELECTs to the left and right of UNION do not have the same number of result columns` | 同上 | SQL 注入破坏查询（植入 P3） |

## 复现

```
python test/fuzz/fuzz_probe.py --planted   # 复现 F1、F2
python test/fuzz/repro_fuzz.py             # 复现 F3、F4
```

（`test/fuzz/planted_exp/` 为植入缺陷的项目副本；`test/fuzz/fuzz_probe.py --planted` 会从
`test/fuzz/planted_exp` 导入，若在仓库 lab4 目录运行则从 `lab4/planted_exp` 导入。）
