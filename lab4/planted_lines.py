import io
import os

root = r'D:\codes\wry\lab1-takeout\lab4\planted_exp'
files = {
    'services/payment_service.py': ['fh = open(path, "w")', 'return stats["revenue_fen"] // stats["order_count"]'],
    'repositories/catalog.py': ["AND name LIKE '%{keyword}%' ORDER BY sales_count DESC"],
    'services/dispatch_service.py': ['if rider is not None and rider.role is not Role.RIDER:'],
}
out = []
for f, ns in files.items():
    L = io.open(os.path.join(root, 'campus_eats', f), encoding='utf-8').read().split('\n')
    for i, l in enumerate(L, 1):
        for n in ns:
            if n in l:
                out.append('%s:%d: %s' % (f, i, l.strip()))
print('\n'.join(o.encode('ascii', 'replace').decode() for o in out))
