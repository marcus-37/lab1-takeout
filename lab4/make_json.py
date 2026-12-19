import io
import json
import os

base = r'D:\codes\wry\lab1-takeout\lab4\analyze'


def w(path, obj):
    p = os.path.join(base, path)
    with io.open(p, 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    print('wrote', p)


pylint_fp = {
    "1": {
        "CWE": "N/A",
        "name": "use-implicit-booleaness-not-comparison-to-zero",
        "File": "campus_eats/services/order_service.py",
        "Line": "140",
        "At": "reason = \"已售罄\" if available == 0 else f\"仅剩 {available} 份\"",
        "note": "误报：`available == 0` 语义清晰且正确，pylint 仅建议改成 `not available`，不是缺陷。"
    },
    "2": {
        "CWE": "N/A",
        "name": "too-many-instance-attributes",
        "File": "campus_eats/models/cart_order.py",
        "Line": "104",
        "At": "class Order:  # 22 个领域字段（状态、金额快照、各类时间戳）",
        "note": "误报：Order 是需求 REQ-008~014/024 的领域实体，字段数量由业务决定；项目的 .pylintrc 也主动屏蔽了该检查。"
    }
}
pylint_tp = {
    "1": {
        "CWE": "N/A",
        "name": "import-outside-toplevel",
        "File": "campus_eats/ui/theme.py",
        "Line": "79",
        "At": "from campus_eats.models.money import fen_to_yuan",
        "note": "真实问题：在函数体内做 import，虽然当前可运行，但会掩盖模块依赖、影响 import 耗时与循环导入判断。"
    },
    "2": {
        "CWE": "N/A",
        "name": "duplicate-code",
        "File": "campus_eats/ui/__init__.py",
        "Line": "1",
        "At": "Similar lines in 2 files: customer_view.py[66:76] == merchant_view.py[63:73]（顶栏退出按钮 + 登出处理）",
        "note": "真实问题：顾客端与商家端的顶栏布局代码重复，改一处容易漏另一处，属于可维护性缺陷。"
    }
}
w('Pylint/true_positive.json', pylint_tp)
w('Pylint/false_positive.json', pylint_fp)

bandit_tp = {
    "1": {
        "CWE": "CWE-390",
        "name": "try_except_pass",
        "File": "campus_eats/ui/main_window.py",
        "Line": "88",
        "At": "except Exception: pass  # 刷新定时器里静默吞掉 scheduler.run_due() 的异常",
        "note": "真实问题：调度器异常被静默吞掉，超时取消等自动任务失败时无任何日志或提示，问题无法被发现。"
    }
}
bandit_fp = {
    "1": {
        "CWE": "CWE-89",
        "name": "hardcoded_sql_expressions",
        "File": "campus_eats/repositories/catalog.py",
        "Line": "121",
        "At": "f\"SELECT * FROM dish WHERE shop_id IN ({marks}) AND status=? AND name LIKE ?\"",
        "note": "误报：f-string 只插入了按参数个数生成的占位符 marks（如 \"?,?,?\"），用户输入 keyword 通过参数化查询传入，不构成注入。"
    },
    "2": {
        "CWE": "CWE-259",
        "name": "hardcoded_password_string",
        "File": "campus_eats/seed.py",
        "Line": "17",
        "At": "DEMO_PASSWORD = \"123456\"",
        "note": "误报：这是初始化演示数据的统一口令，README 已写明，不涉及生产凭据。"
    },
    "3": {
        "CWE": "CWE-703",
        "name": "assert_used",
        "File": "campus_eats/repositories/accounts.py",
        "Line": "46",
        "At": "assert account.created_at is not None, \"created_at 必须由服务层按服务端时钟设置\"",
        "note": "误报：内部不变量断言，用于拦截编程错误；原型未以 -O 运行，不属于安全缺陷。"
    },
    "4": {
        "CWE": "CWE-703",
        "name": "assert_used",
        "File": "campus_eats/repositories/orders.py",
        "Line": "39",
        "At": "assert order.created_at is not None, \"created_at 必须由服务层设置\"",
        "note": "误报：同 accounts.py:46，内部不变量断言。"
    }
}
w('Bandit/true_positive.json', bandit_tp)
w('Bandit/false_positive.json', bandit_fp)

llm_tp = {
    "1": {
        "CWE": "CWE-682",
        "name": "forceRefundOverRefund",
        "File": "campus_eats/services/aftersale_service.py",
        "Line": "113",
        "At": "refund_fen = payment.amount_fen if payment else 0",
        "note": "管理员强制退款时按整单实付退款，未扣除已部分退款的金额；部分退款后再强制退款会因累计退款超过实付而抛 ValidationError。"
    },
    "2": {
        "CWE": "CWE-682",
        "name": "dispatchCancelOverRefund",
        "File": "campus_eats/services/dispatch_service.py",
        "Line": "122",
        "At": "refund_fen=order.pay_amount_fen, operator=operator",
        "note": "配送异常管理员取消同样按整单实付退款，部分退款后必抛错，订单卡在配送异常。"
    },
    "3": {
        "CWE": "CWE-682",
        "name": "stockDateMismatchAcrossMidnight",
        "File": "campus_eats/services/payment_service.py",
        "Line": "193",
        "At": "today = self._ctx.clock.now().date()  # _confirm_stock；order_service.py:487 的 _release_order_stock 同样",
        "note": "库存按「菜品+日期」分行，预占发生在下单日；跨午夜后支付确认/超时释放却去操作次日的新行，条件不满足被静默跳过，预占永久残留。"
    },
    "4": {
        "CWE": "CWE-703",
        "name": "refundBeforeStateCheck",
        "File": "campus_eats/services/aftersale_service.py",
        "Line": "89",
        "At": "self._payments.settle_refund(refund, agree, merchant, reason)\\nif agree: self._orders.cancel(...)",
        "note": "handle_cancel_apply 先把钱退给顾客再取消订单；若期间商家已出餐（待配送），cancel 会因非法迁移抛错，结果钱已退、订单仍在待配送可继续配送。settle_as_admin 也有同类问题（127 行仅在制作中才取消）。"
    },
    "5": {
        "CWE": "CWE-20",
        "name": "rejectWithoutStateCheck",
        "File": "campus_eats/services/order_service.py",
        "Line": "252",
        "At": "def reject(self, merchant, order_id, reason): ... self._refund_cancel(...)",
        "note": "商家拒单没有校验订单状态：对未支付订单拒单时退款为 0 且 release_stock=False，预占库存永不释放；对制作中订单拒单可绕过商家同意取消流程。"
    }
}
llm_fp = {
    "1": {
        "CWE": "CWE-20",
        "name": "unicodeDigitsBypassPriceRegex",
        "File": "campus_eats/models/money.py",
        "Line": "12",
        "At": "_YUAN_RE = re.compile(r\"^\\d{1,7}(?:\\.\\d{1,2})?$\")",
        "note": "误报：模型怀疑 \\d 会匹配全角/阿拉伯-印度数字导致绕过校验，实测 int() 同样接受这些数字，金额解析结果正确，不构成缺陷。"
    }
}
w('LLM/true_positive.json', llm_tp)
w('LLM/false_positive.json', llm_fp)
print('done')
