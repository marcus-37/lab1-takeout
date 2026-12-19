import io
import json
import os

obj = {
    "说明": "在 planted_exp 副本中主动植入 4 个缺陷后，用三种工具重新扫描的检出结果。主 JSON（true_positive/false_positive）记录原始项目上的 5 条抽样报告，本文件记录植入缺陷的检出对照。",
    "defects": [
        {
            "id": "P1",
            "CWE": "CWE-772",
            "name": "UnclosedFileResourceLeak",
            "File": "campus_eats/services/payment_service.py",
            "Line": "196",
            "At": "fh = open(path, \"w\")  # 未使用 with，未 close，未指定 encoding",
            "where": "PaymentService.export_daily_report（植入）",
            "detected": {
                "Pylint": ["W1514 unspecified-encoding", "R1732 consider-using-with"],
                "Bandit": [],
                "LLM": ["报告为资源泄漏（文件句柄未关闭）"]
            }
        },
        {
            "id": "P2",
            "CWE": "CWE-369",
            "name": "DivideByZeroWhenNoOrders",
            "File": "campus_eats/services/payment_service.py",
            "Line": "202",
            "At": "return stats[\"revenue_fen\"] // stats[\"order_count\"]",
            "where": "PaymentService.average_order_value（植入）",
            "detected": {
                "Pylint": [],
                "Bandit": [],
                "LLM": ["报告为除零（当日无订单时 order_count 为 0）"]
            }
        },
        {
            "id": "P3",
            "CWE": "CWE-89",
            "name": "SQLInjectionInSearch",
            "File": "campus_eats/repositories/catalog.py",
            "Line": "122",
            "At": "f\"AND name LIKE '%{keyword}%' ORDER BY sales_count DESC\"",
            "where": "DishRepository.search_on_shelf（植入，把参数化 LIKE 改成字符串拼接）",
            "detected": {
                "Pylint": [],
                "Bandit": ["B608 hardcoded_sql_expressions (MEDIUM)"],
                "LLM": ["报告为 SQL 注入"]
            }
        },
        {
            "id": "P4",
            "CWE": "CWE-476",
            "name": "NullDerefOnMissingRider",
            "File": "campus_eats/services/dispatch_service.py",
            "Line": "263",
            "At": "if rider is not None and rider.role is not Role.RIDER:  # 原 None 直接返回",
            "where": "DispatchService._require_rider（植入，去掉 rider is None 的判空，后续 rider.online 将空指针解引用）",
            "detected": {
                "Pylint": [],
                "Bandit": [],
                "LLM": ["报告为空指针解引用"]
            }
        }
    ]
}

p = os.path.join(r'D:\codes\wry\lab1-takeout\lab4\analyze', 'planted_experiment.json')
with io.open(p, 'w', encoding='utf-8') as f:
    json.dump(obj, f, ensure_ascii=False, indent=2)
print('wrote', p)
