import io
import os

root = r'D:\codes\wry\lab1-takeout\lab3\campus_eats'
needles = {
    'services/aftersale_service.py': [
        'refund_fen = payment.amount_fen',
        'self._payments.settle_refund(refund, agree, merchant, reason)',
        'if agree and order.status is OrderStatus.COOKING:',
        'self._orders.cancel(order.order_id, "管理员仲裁',
    ],
    'services/dispatch_service.py': ['refund_fen=order.pay_amount_fen'],
    'services/payment_service.py': ['today = self._ctx.clock.now().date()', 'refund.reason = f'],
    'services/order_service.py': ['today = self._ctx.clock.now().date()', 'def reject', 'def _release_order_stock'],
    'repositories/orders.py': ['UPDATE refund SET status=?'],
    'ui/theme.py': ['from campus_eats.models.money import fen_to_yuan'],
}
out = []
for f, ns in needles.items():
    L = io.open(os.path.join(root, f), encoding='utf-8').read().split('\n')
    for n in ns:
        for i, l in enumerate(L, 1):
            if n in l:
                out.append('%s:%d: %s' % (f, i, l.strip()))
io.open(r'C:\Users\marcus\AppData\Local\Temp\opencode\lines.txt', 'w', encoding='utf-8').write('\n'.join(out))
print('\n'.join(o.encode('ascii', 'replace').decode() for o in out))
