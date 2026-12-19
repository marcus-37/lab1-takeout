"""实验四 回归测试：针对软件分析阶段定位并修复的缺陷（REQ-014/016/022/026/011/005）。

每个测试对应一条 LLM 静态分析报告的真实缺陷，修复前应当失败、修复后通过。
"""

from datetime import datetime

import pytest

from campus_eats.app import App
from campus_eats.models.enums import OrderStatus, RefundStatus, TaskStatus
from campus_eats.models.errors import ValidationError
from campus_eats.services.clock import FakeClock
from tests.conftest import pay_order, place_order


def rider_online(app, phone="13700000001"):
    """取一个在线的同片区骑手（张记小炒在 A 片区）。"""
    rider = app.repos.accounts.find_by_phone(phone)
    app.dispatch.set_rider_online(rider, True)
    return rider


# ---------- 缺陷 1：强制退款未扣除已部分退款 ----------

def test_force_refund_after_partial_refund(app, customer, merchant, dish_tomato, admin):
    """部分退款 500 分后管理员强制退款，应只退剩余额度而不是整单实付。"""
    order = pay_order(app, customer, place_order(app, customer, dish_tomato, qty=2))
    app.orders.accept(merchant, order.order_id)
    app.orders.refund_partial(order.order_id, 500, "漏做一份", merchant)
    app.aftersale.force_refund(admin, order.order_id, "商家责任")
    fresh = app.repos.orders.get(order.order_id)
    assert fresh.status is OrderStatus.CANCELLED
    assert fresh.refunded_fen == fresh.pay_amount_fen


# ---------- 缺陷 2：配送异常管理员取消时按实付全额退款 ----------

def test_admin_cancel_after_partial_refund(app, customer, merchant, dish_tomato, admin):
    """部分退款后配送失败，管理员取消应退剩余额度，不得因超额抛错。"""
    order = pay_order(app, customer, place_order(app, customer, dish_tomato, qty=2))
    app.orders.accept(merchant, order.order_id)
    app.orders.refund_partial(order.order_id, 500, "漏做一份", merchant)
    app.orders.ready(merchant, order.order_id)
    task = app.repos.tasks.get_by_order(order.order_id)
    rider = rider_online(app)
    app.dispatch.assign(admin, task.task_id, rider.account_id)
    app.dispatch.accept_task(rider, task.task_id)
    app.dispatch.report_exception(rider, task.task_id, "联系不上顾客")
    app.dispatch.cancel_by_admin(admin, task.task_id, "核实无法送达")
    fresh = app.repos.orders.get(order.order_id)
    assert fresh.status is OrderStatus.CANCELLED
    assert fresh.refunded_fen == fresh.pay_amount_fen


# ---------- 缺陷 3：跨日支付/取消时库存行用错日期 ----------

def test_pay_after_midnight_confirms_order_date_stock():
    """23:50 下单预占、次日 00:10 支付，应确认下单当天的库存行。"""
    start = datetime(2026, 11, 8, 23, 50, 0)
    app = App(":memory:", clock=FakeClock(start))
    try:
        customer = app.repos.accounts.find_by_phone("13800000001")
        shop = next(s for s in app.shops.list_operating() if s.name == "张记小炒")
        dish = next(d.dish for d in app.catalog.list_shop_dishes(shop.shop_id)
                    if d.dish.name == "番茄炒蛋")
        order = place_order(app, customer, dish, qty=2)
        app.clock.advance(minutes=20)               # 跨到次日 00:10
        app.payments.pay(customer, order.order_id)
        stock = app.repos.stocks.get_or_create(dish.dish_id, order.created_at.date(),
                                               dish.daily_qty)
        assert stock.reserved_qty == 0
        assert stock.sold_qty == 2
    finally:
        app.close()


def test_timeout_release_after_midnight_uses_order_date_stock():
    """23:50 下单、次日 00:25 超时取消，应释放下单当天的预占库存。"""
    start = datetime(2026, 11, 8, 23, 50, 0)
    app = App(":memory:", clock=FakeClock(start))
    try:
        customer = app.repos.accounts.find_by_phone("13800000001")
        shop = next(s for s in app.shops.list_operating() if s.name == "张记小炒")
        dish = next(d.dish for d in app.catalog.list_shop_dishes(shop.shop_id)
                    if d.dish.name == "番茄炒蛋")
        order = place_order(app, customer, dish, qty=2)
        app.clock.advance(minutes=35)
        app.orders.cancel_unpaid_timeouts()
        stock = app.repos.stocks.get_or_create(dish.dish_id, order.created_at.date(),
                                               dish.daily_qty)
        assert stock.reserved_qty == 0
        assert app.repos.orders.get(order.order_id).status is OrderStatus.CANCELLED
    finally:
        app.close()


# ---------- 缺陷 4：取消申请同意前未校验订单状态 ----------

def test_handle_cancel_apply_rejects_when_already_ready(app, customer, merchant,
                                                         dish_tomato):
    """顾客申请取消后商家已出餐，商家不能再同意取消（否则退款后取消失败）。"""
    order = pay_order(app, customer, place_order(app, customer, dish_tomato))
    app.orders.accept(merchant, order.order_id)
    app.aftersale.apply_cancel(customer, order.order_id, "等太久")
    pending = [r for r in app.payments.list_refunds(order.order_id)
               if r.status is RefundStatus.PENDING][0]
    app.orders.ready(merchant, order.order_id)      # 商家出餐
    with pytest.raises(ValidationError, match="出餐"):
        app.aftersale.handle_cancel_apply(merchant, pending.refund_id, True, "同意")
    fresh = app.repos.orders.get(order.order_id)
    assert fresh.status is OrderStatus.PENDING_DELIVERY
    assert fresh.refunded_fen == 0
    assert app.repos.refunds.get(pending.refund_id).status is RefundStatus.PENDING


def test_settle_as_admin_rejects_when_already_ready(app, customer, merchant,
                                                     dish_tomato, admin):
    """管理员仲裁同意前同样要求订单仍处于制作中。"""
    order = pay_order(app, customer, place_order(app, customer, dish_tomato))
    app.orders.accept(merchant, order.order_id)
    app.aftersale.apply_cancel(customer, order.order_id, "等太久")
    pending = [r for r in app.payments.list_refunds(order.order_id)
               if r.status is RefundStatus.PENDING][0]
    app.orders.ready(merchant, order.order_id)
    with pytest.raises(ValidationError, match="出餐"):
        app.aftersale.settle_as_admin(admin, pending.refund_id, True, "仲裁同意")
    fresh = app.repos.orders.get(order.order_id)
    assert fresh.status is OrderStatus.PENDING_DELIVERY
    assert fresh.refunded_fen == 0


# ---------- 缺陷 5：商家拒单未校验订单状态 ----------

def test_reject_only_pending_accept(app, customer, merchant, dish_tomato):
    """待支付订单不能拒单（否则预占库存永不释放），制作中订单也不能直接拒单。"""
    order = place_order(app, customer, dish_tomato, qty=2)
    with pytest.raises(ValidationError, match="待接单"):
        app.orders.reject(merchant, order.order_id, "不想做")
    assert app.repos.orders.get(order.order_id).status is OrderStatus.PENDING_PAY
    stock = app.repos.stocks.get_or_create(dish_tomato.dish_id,
                                           app.clock.now().date(),
                                           dish_tomato.daily_qty)
    assert stock.reserved_qty == 2

    paid = pay_order(app, customer, place_order(app, customer, dish_tomato))
    app.orders.accept(merchant, paid.order_id)
    with pytest.raises(ValidationError, match="待接单"):
        app.orders.reject(merchant, paid.order_id, "不想做")


# ---------- 缺陷 6：拒绝退款不校验原因且原因未持久化 ----------

def test_reject_refund_requires_reason_and_persists(app, customer, merchant,
                                                     dish_tomato):
    """拒绝退款必须填原因；原因要写入数据库，重新读取仍能查到。"""
    order = pay_order(app, customer, place_order(app, customer, dish_tomato))
    app.orders.accept(merchant, order.order_id)
    app.aftersale.apply_cancel(customer, order.order_id, "等太久")
    pending = [r for r in app.payments.list_refunds(order.order_id)
               if r.status is RefundStatus.PENDING][0]
    with pytest.raises(ValidationError, match="原因"):
        app.aftersale.handle_cancel_apply(merchant, pending.refund_id, False, "  ")
    app.aftersale.handle_cancel_apply(merchant, pending.refund_id, False, "已在出锅")
    fresh = app.repos.refunds.get(pending.refund_id)
    assert fresh.status is RefundStatus.REJECTED
    assert "已在出锅" in fresh.reason
