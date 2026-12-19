"""并发正确性自测：并发注册同名、并发 bootstrap、并发新增记录 ID 不重复。"""
import json
import secrets
import sys
import threading
import urllib.error
import urllib.request

BASE = 'http://127.0.0.1:8080'
TOKEN = sys.argv[1] if len(sys.argv) > 1 else ''


def post(path, payload, token=None):
    req = urllib.request.Request(BASE + path, data=json.dumps(payload).encode('utf-8'), method='POST')
    req.add_header('Content-Type', 'application/json')
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read().decode('utf-8'))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode('utf-8'))


def race(fn, n):
    results = [None] * n
    barrier = threading.Barrier(n)

    def run(i):
        barrier.wait()
        results[i] = fn(i)

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


# 1) 并发 bootstrap
res = race(lambda i: post('/v1/bootstrap', {'username': 'course_admin', 'password': 'Course#2027'}, token=TOKEN), 8)
codes = sorted(c for c, _ in res)
print('bootstrap race:', codes.count(201), 'x201,', codes.count(409), 'x409 ->', 'PASS' if codes.count(201) == 1 and codes.count(409) == 7 else 'FAIL')

admin_token = post('/v1/auth/login', {'username': 'course_admin', 'password': 'Course#2027'})[1]['accessToken']

# 2) 并发注册同一用户名
res = race(lambda i: post('/v1/accounts', {'username': 'race_user', 'password': 'Race#2027x'}), 10)
codes = sorted(c for c, _ in res)
print('register race:', codes.count(201), 'x201,', codes.count(409), 'x409 ->',
      'PASS' if codes.count(201) == 1 and codes.count(409) == 9 else 'FAIL')

# 3) 并发新增记录，ID 不重复
def create_item(i):
    req = urllib.request.Request(BASE + '/v1/item', data=json.dumps({'value': 100 + i}).encode('utf-8'), method='POST')
    req.add_header('Content-Type', 'application/json')
    req.add_header('Authorization', 'Bearer ' + admin_token)
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.status, json.loads(r.read().decode('utf-8'))

res = race(create_item, 30)
ids = [body.get('id') for code, body in res if code == 201]
print('item race:', len(ids), 'ids, unique', len(set(ids)), '->', 'PASS' if len(ids) == 30 and len(set(ids)) == 30 else 'FAIL')

# 4) 并发登出同一令牌只生效一次，第二次 401
login = post('/v1/auth/login', {'username': 'course_admin', 'password': 'Course#2027'})[1]
tok = login['accessToken']


def logout(_):
    req = urllib.request.Request(BASE + '/v1/auth/logout', method='POST')
    req.add_header('Authorization', 'Bearer ' + tok)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


res = race(logout, 5)
print('logout race:', sorted(res), '->', 'PASS' if res.count(204) == 1 else 'FAIL')
