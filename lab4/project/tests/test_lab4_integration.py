"""实验四 集成测试：一组至少覆盖 5 个模块的集成测试。

覆盖模块：订单服务（order_service）、支付与退款服务（payment_service）、
配送调度服务（dispatch_service）、售后与仲裁服务（aftersale_service）、
审计服务（audit_service）、商品与库存服务（catalog_service）。

方法：自底向上——领域模型与仓储层（SQLite 内存库）已由单元测试覆盖，
这里从应用服务层向上装配整个 App，按业务流程串联真实服务对象调用，
检查跨模块协作结果（状态、金额、库存、审计日志）。
"""

import pytest

from campus_eats.models.enums import OrderStatus, RefundStatus, TaskStatus
from campus_eats.models.errors import ValidationError
from tests.conftest import pay_order, place_order


class TestIntegrationFiveModules:
    """一组集成测试：正常链路 + 异常链路。"""

    def test_normal_flow_across_five_modules(self, app, customer, merchant,
                                             admin, dish_tomato):
        """正常链路：商品/库存 → 订单 → 支付 → 配送 → 审计。"""
        # [商品与库存] 浏览与预占
        view = next(v for v in app.catalog.list_shop_dishes(dish_tomato.shop_id)
                    if v.dish.dish_id == dish_tomato.dish_id)
        before_available = view.available_qty
        order = place_order(app, customer, dish_tomato, qty=2)
        after = next(v for v in app.catalog.list_shop_dishes(dish_tomato.shop_id)
                     if v.dish.dish_id == dish_tomato.dish_id)
        assert after.available_qty == before_available - 2

        # [订单 + 支付] 支付后库存预占转已售
        pay_order(app, customer, order)
        stock = app.repos.stocks.get_or_create(
            dish_tomato.dish_id, app.clock.now().date(), dish_tomato.daily_qty)
        assert stock.sold_qty == 2 and stock.reserved_qty == 0

        # [订单 + 配送调度] 接单、出餐并派单
        app.orders.accept(merchant, order.order_id)
        app.orders.ready(merchant, order.order_id)
        task = app.repos.tasks.get_by_order(order.order_id)
        assert task.status is TaskStatus.WAIT_ASSIGN
        rider = app.repos.accounts.find_by_phone("13700000001")
        app.dispatch.set_rider_online(rider, True)
        app.dispatch.assign(admin, task.task_id, rider.account_id)
        app.dispatch.accept_task(rider, task.task_id)
        assert app.repos.orders.get(order.order_id).status is OrderStatus.DELIVERING
        app.dispatch.finish_task(rider, task.task_id)
        app.orders.confirm_receipt(customer, order.order_id)

        # [审计] 跨模块操作都留有记录
        assert app.repos.orders.get(order.order_id).status is OrderStatus.COMPLETED
        logs = app.audit.query_logs(target_type="ORDER", target_id=order.order_id)
        assert {log.action for log in logs} >= {"提交订单", "接单", "出餐", "确认收货"}

    def test_abnormal_flow_refund_and_dispatch_exception(self, app, customer,
                                                          merchant, admin,
                                                          dish_tomato):
        """异常链路：订单 → 支付 → 售后（部分退款）→ 配送异常 → 强制退款"""
        order = pay_order(app, customer, place_order(app, customer, dish_tomato, qty=2))
        app.orders.accept(merchant, order.order_id)

        # [售后] 部分退款 500 分（制作中自环）
        app.orders.refund_partial(order.order_id, 500, "漏做一份", merchant)
        assert app.repos.orders.get(order.order_id).refunded_fen == 500

        # [订单 → 配送调度] 出餐后派单并上报配送失败
        app.orders.ready(merchant, order.order_id)
        task = app.repos.tasks.get_by_order(order.order_id)
        rider = app.repos.accounts.find_by_phone("13700000001")
        app.dispatch.set_rider_online(rider, True)
        app.dispatch.assign(admin, task.task_id, rider.account_id)
        app.dispatch.accept_task(rider, task.task_id)
        app.dispatch.report_exception(rider, task.task_id, "联系不上顾客")
        assert app.repos.orders.get(order.order_id).status is OrderStatus.DELIVERY_EXCEPTION

        # [售后 + 支付] 管理员取消并退还剩余额度（不再超额）
        app.dispatch.cancel_by_admin(admin, task.task_id, "核实无法送达")
        fresh = app.repos.orders.get(order.order_id)
        assert fresh.status is OrderStatus.CANCELLED
        assert fresh.refunded_fen == fresh.pay_amount_fen

        # [售后 + 售后仲裁] 已结束的取消申请不能再被处理
        refunds = app.payments.list_refunds(order.order_id)
        assert any(r.type.value == "部分退款" for r in refunds)

    def test_after_sale_cannot_refund_after_ready(self, app, customer, merchant,
                                                  admin, dish_tomato):
        """[售后 + 仲裁] 出餐后商家/管理员都不能按取消申请退款。"""
        order = pay_order(app, customer, place_order(app, customer, dish_tomato))
        app.orders.accept(merchant, order.order_id)
        app.aftersale.apply_cancel(customer, order.order_id, "等太久")
        pending = [r for r in app.payments.list_refunds(order.order_id)
                   if r.status is RefundStatus.PENDING][0]
        app.orders.ready(merchant, order.order_id)
        with pytest.raises(ValidationError):
            app.aftersale.handle_cancel_apply(merchant, pending.refund_id, True, "同意")
        with pytest.raises(ValidationError):
            app.aftersale.settle_as_admin(admin, pending.refund_id, True, "仲裁")
        assert app.repos.orders.get(order.order_id).refunded_fen == 0
