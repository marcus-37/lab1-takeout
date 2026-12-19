"""实验五 接口自测脚本：覆盖契约的主要正常/异常分支，并生成 HTML 报告（供报告截图）。

用法：先启动一个全新的服务（空数据目录 + COURSE_BOOTSTRAP_TOKEN），再运行本脚本。
    python tests/api_selftest.py --base http://127.0.0.1:8080 --token <初始化令牌> --out _selftest/selftest.html
"""
import argparse
import html
import json
import secrets
import sys
import urllib.error
import urllib.request

BASE = ''
TOKEN = ''
CASES = []
COUNTER = [0]


def call(method, path, body=None, token=None, ctype='application/json', raw=None):
    url = BASE + path
    data = raw if raw is not None else (json.dumps(body).encode('utf-8') if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header('Content-Type', ctype)
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            text = r.read().decode('utf-8')
            return r.status, (json.loads(text) if text else None), dict(r.headers)
    except urllib.error.HTTPError as e:
        text = e.read().decode('utf-8')
        return e.code, (json.loads(text) if text else None), dict(e.headers)


def step(op, expected, status, body, ok, detail=''):
    COUNTER[0] += 1
    CASES.append({'seq': COUNTER[0], 'op': op, 'expected': expected, 'actual': status,
                  'ok': bool(ok), 'detail': detail})
    print(('PASS ' if ok else 'FAIL ') + '%02d %s | 期望 %s 实际 %s %s' % (
        COUNTER[0], op, expected, status, detail))
    return ok


def main():
    global BASE, TOKEN
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='http://127.0.0.1:8080')
    ap.add_argument('--token', required=True)
    ap.add_argument('--out', default='selftest.html')
    args = ap.parse_args()
    BASE, TOKEN = args.base.rstrip('/'), args.token

    # ---------- 空库与初始化 ----------
    st, body, _ = call('GET', '/v1/ready')
    step('GET /v1/ready（空库）', '200 initialized=false',
         st, body, st == 200 and body == {'ready': True, 'contract': 'common-v1', 'project': 'food', 'initialized': False}, str(body))

    st, body, _ = call('POST', '/v1/bootstrap', {'username': 'course_admin', 'password': 'Course#2027'})
    step('POST /v1/bootstrap 缺少令牌', '401', st, body, st == 401 and body.get('code') == 'UNAUTHENTICATED', '')

    st, body, hdr = call('POST', '/v1/bootstrap', {'username': 'course_admin', 'password': 'Course#2027'}, token='wrong-token-000000')
    step('POST /v1/bootstrap 错误令牌', '401 + WWW-Authenticate: Bearer', st, body,
         st == 401 and body.get('code') == 'UNAUTHENTICATED' and hdr.get('WWW-Authenticate') == 'Bearer', '')

    st, body, _ = call('POST', '/v1/accounts', {'username': 'early_bird', 'password': 'Password#1'})
    step('空库时注册普通账号', '409 NOT_INITIALIZED', st, body, st == 409 and body.get('code') == 'NOT_INITIALIZED', '')
    st, body, _ = call('POST', '/v1/accounts', {'username': 'early_bird', 'password': 'Password#1'})
    # （该请求应仍返回 NOT_INITIALIZED，说明账号没有被创建）

    st, body, _ = call('POST', '/v1/bootstrap', {'username': 'course_admin'}, token=TOKEN)
    step('POST /v1/bootstrap 缺字段', '422 INVALID_REQUEST', st, body, st == 422 and body.get('code') == 'INVALID_REQUEST', '')

    st, body, hdr = call('POST', '/v1/bootstrap', {'username': 'course_admin', 'password': 'Course#2027'}, token=TOKEN)
    step('POST /v1/bootstrap 正确令牌', '201 admin / 课程业务管理员', st, body,
         st == 201 and body.get('role') == 'admin' and body.get('displayName') == '课程业务管理员'
         and body.get('status') == 'active' and set(body) == {'id', 'username', 'displayName', 'role', 'status'}, str(body))
    admin = body

    st, body, _ = call('GET', '/v1/ready')
    step('GET /v1/ready（初始化后）', '200 initialized=true', st, body,
         st == 200 and body and body.get('initialized') is True, '')

    st, body, _ = call('POST', '/v1/bootstrap', {'username': 'other_admin', 'password': 'Course#2027'}, token=TOKEN)
    step('重复初始化', '409 ALREADY_INITIALIZED', st, body, st == 409 and body.get('code') == 'ALREADY_INITIALIZED', '')

    # ---------- 登录 / 身份 ----------
    st, body, hdr = call('POST', '/v1/auth/login', {'username': 'course_admin', 'password': 'WrongPass#1'})
    step('管理员错误密码登录', '401 INVALID_CREDENTIALS + 挑战头', st, body,
         st == 401 and body.get('code') == 'INVALID_CREDENTIALS' and bool(hdr.get('WWW-Authenticate')), '')

    st, body, _ = call('POST', '/v1/auth/login', {'username': 'course_admin', 'password': 'Course#2027'})
    step('管理员登录', '200 accessToken / user', st, body,
         st == 200 and body.get('tokenType') == 'Bearer' and body.get('accessToken')
         and body.get('user') == admin, '')
    admin_token = body['accessToken']

    st, body, _ = call('GET', '/v1/me', token=admin_token)
    step('GET /v1/me（管理员）', '200 与登录 user 一致', st, body, st == 200 and body == admin, '')

    st, body, hdr = call('GET', '/v1/me')
    step('GET /v1/me 无令牌', '401 UNAUTHENTICATED + Bearer', st, body,
         st == 401 and body.get('code') == 'UNAUTHENTICATED' and hdr.get('WWW-Authenticate') == 'Bearer', '')

    st, body, _ = call('POST', '/v1/auth/login', {'username': 'course_admin', 'password': 'Course#2027'})
    admin_token2 = body['accessToken']
    step('再次登录签发独立令牌', '200 且两次 accessToken 不同', st, body,
         st == 200 and admin_token2 != admin_token, '')

    st, body, _ = call('POST', '/v1/auth/logout', token=admin_token2)
    step('POST /v1/auth/logout', '204 空正文', st, body, st == 204 and body is None, '')
    st, body, _ = call('GET', '/v1/me', token=admin_token2)
    step('登出后旧令牌访问 /v1/me', '401', st, body, st == 401, '')
    st, body, _ = call('GET', '/v1/me', token=admin_token)
    step('另一会话令牌仍有效', '200', st, body, st == 200, '')

    # ---------- 注册与账号权限 ----------
    st, body, _ = call('POST', '/v1/accounts', {'username': 'lab_member', 'password': 'Member#2027'})
    step('注册普通账号', '201 role=customer', st, body, st == 201 and body.get('role') == 'customer'
         and body.get('status') == 'active' and body.get('displayName') == 'lab_member', str(body))
    member = body

    st, body, _ = call('POST', '/v1/accounts', {'username': 'lab_member', 'password': 'Member#2027'})
    step('重复注册', '409 USERNAME_TAKEN', st, body, st == 409 and body.get('code') == 'USERNAME_TAKEN', '')

    st, body, _ = call('POST', '/v1/accounts', {'username': 'hacker', 'password': 'Hacker#2027', 'role': 'admin'})
    step('注册时夹带 role 字段', '422 INVALID_REQUEST', st, body, st == 422 and body.get('code') == 'INVALID_REQUEST', '')

    st, body, _ = call('POST', '/v1/accounts', {'username': 'X', 'password': 'short'})
    step('用户名/密码不合规', '422 INVALID_REQUEST', st, body, st == 422 and body.get('code') == 'INVALID_REQUEST', '')

    st, body, _ = call('POST', '/v1/auth/login', {'username': 'lab_member', 'password': 'Member#2027'})
    step('普通账号登录', '200', st, body, st == 200, '')
    member_token = body['accessToken']

    st, body, _ = call('GET', '/v1/accounts', token=member_token)
    step('普通账号读账号列表', '403 FORBIDDEN', st, body, st == 403 and body.get('code') == 'FORBIDDEN', '')

    st, body, _ = call('GET', '/v1/accounts')
    step('无令牌读账号列表', '401 UNAUTHENTICATED', st, body, st == 401 and body.get('code') == 'UNAUTHENTICATED', '')

    st, body, _ = call('GET', '/v1/accounts', token=admin_token)
    ok = st == 200 and [a['id'] for a in body.get('items', [])] == sorted(a['id'] for a in body.get('items', [])) \
        and {a['id'] for a in body.get('items', [])} == {admin['id'], member['id']}
    step('管理员读账号列表', '200 items 含两账号且 id 升序', st, body, ok, '')

    st, body, _ = call('PUT', '/v1/accounts/%s/access' % member['id'], {'role': 'admin', 'status': 'active'}, token=member_token)
    step('普通账号尝试改权限', '403 FORBIDDEN', st, body, st == 403 and body.get('code') == 'FORBIDDEN', '')

    st, body, _ = call('PUT', '/v1/accounts/%s/access' % admin['id'], {'role': 'customer', 'status': 'active'}, token=admin_token)
    step('管理员修改自己', '403 FORBIDDEN', st, body, st == 403 and body.get('code') == 'FORBIDDEN', '')

    st, body, _ = call('PUT', '/v1/accounts/nosuch/access', {'role': 'admin', 'status': 'active'}, token=admin_token)
    step('修改不存在的账号', '404 NOT_FOUND', st, body, st == 404 and body.get('code') == 'NOT_FOUND', '')

    st, body, _ = call('PUT', '/v1/accounts/%s/access' % member['id'], {'role': 'superman', 'status': 'active'}, token=admin_token)
    step('提交不支持的角色', '422 INVALID_REQUEST', st, body, st == 422 and body.get('code') == 'INVALID_REQUEST', '')

    st, body, _ = call('PUT', '/v1/accounts/%s/access' % member['id'], {'role': 'customer', 'status': 'active'}, token=admin_token)
    step('相同角色与状态提交', '200 且原令牌保持有效', st, body, st == 200 and body == member, '')
    st, body, _ = call('GET', '/v1/me', token=member_token)
    step('同值提交后普通用户令牌仍有效', '200', st, body, st == 200, '')

    st, body, _ = call('PUT', '/v1/accounts/%s/access' % member['id'], {'role': 'admin', 'status': 'active'}, token=admin_token)
    step('提升普通账号为管理员', '200 role=admin', st, body, st == 200 and body.get('role') == 'admin', '')
    st, body, _ = call('GET', '/v1/me', token=member_token)
    step('权限变化后旧令牌被撤销', '401', st, body, st == 401, '')
    st, body, _ = call('POST', '/v1/auth/login', {'username': 'lab_member', 'password': 'Member#2027'})
    member_token = body['accessToken']
    step('提升后重新登录', '200 user.role=admin', st, body, st == 200 and body['user']['role'] == 'admin', '')

    st, body, _ = call('PUT', '/v1/accounts/%s/access' % member['id'], {'role': 'customer', 'status': 'disabled'}, token=admin_token)
    step('停用普通账号', '200 status=disabled', st, body, st == 200 and body.get('status') == 'disabled', '')
    st, body, hdr = call('POST', '/v1/auth/login', {'username': 'lab_member', 'password': 'Member#2027'})
    step('停用账号登录', '401 INVALID_CREDENTIALS', st, body, st == 401 and body.get('code') == 'INVALID_CREDENTIALS', '')
    st, body, _ = call('PUT', '/v1/accounts/%s/access' % member['id'], {'role': 'customer', 'status': 'active'}, token=admin_token)
    step('重新启用账号', '200 status=active', st, body, st == 200 and body.get('status') == 'active', '')
    st, body, _ = call('POST', '/v1/auth/login', {'username': 'lab_member', 'password': 'Member#2027'})
    member_token = body['accessToken']
    step('重新启用后普通账号登录', '200 role=customer', st, body, st == 200 and body['user']['role'] == 'customer', '')

    # ---------- 业务记录 /v1/item ----------
    st, body, _ = call('POST', '/v1/item', {'value': 990}, token=admin_token)
    step('管理员新增 990 分记录', '201 {"id"}', st, body, st == 201 and list(body) == ['id'], str(body))
    item1 = body['id']

    st, body, _ = call('POST', '/v1/item', {'value': 350}, token=admin_token)
    item2 = body['id']
    step('管理员新增 350 分记录', '201 且 id 与上一条不同', st, body, st == 201 and item2 != item1, '')

    st, body, _ = call('GET', '/v1/item', token=member_token)
    step('普通账号读列表', '200 含两条记录', st, body, st == 200 and len(body.get('items', [])) == 2, '')

    st, body, _ = call('GET', '/v1/item?id=' + item1, token=member_token)
    step('普通账号读单条', '200 value=990', st, body, st == 200 and body == {'id': item1, 'value': 990}, '')

    st, body, _ = call('PATCH', '/v1/item?id=' + item1, {'value': 1200}, token=member_token)
    step('普通账号尝试修改金额', '403 FORBIDDEN', st, body, st == 403 and body.get('code') == 'FORBIDDEN', '')

    st, body, _ = call('POST', '/v1/item', {'value': 1200}, token=member_token)
    step('普通账号尝试新增记录', '403 FORBIDDEN', st, body, st == 403, '')

    st, body, _ = call('DELETE', '/v1/item?id=' + item2, token=member_token)
    step('普通账号尝试删除记录', '403 FORBIDDEN', st, body, st == 403, '')

    st, body, _ = call('GET', '/v1/item?id=' + item1, token=admin_token)
    step('被拒修改后原值仍为 990', '200 value=990', st, body, st == 200 and body.get('value') == 990, '')

    st, body, _ = call('PATCH', '/v1/item?id=' + item1, {'value': 1200}, token=admin_token)
    step('管理员修改为 1200', '200 value=1200', st, body, st == 200 and body == {'id': item1, 'value': 1200}, '')

    st, body, _ = call('GET', '/v1/item?id=' + item2, token=admin_token)
    step('另一条记录仍为 350', '200 value=350', st, body, st == 200 and body.get('value') == 350, '')

    st, body, _ = call('DELETE', '/v1/item?id=' + item2, token=admin_token)
    step('管理员删除第二条', '204 空正文', st, body, st == 204 and body is None, '')

    st, body, _ = call('GET', '/v1/item?id=' + item2, token=admin_token)
    step('查询已删除记录', '404 NOT_FOUND', st, body, st == 404 and body.get('code') == 'NOT_FOUND', '')

    st, body, _ = call('GET', '/v1/item', token=admin_token)
    step('删除后列表只剩第一条', '200 items=[第一条 1200]', st, body,
         st == 200 and body.get('items') == [{'id': item1, 'value': 1200}], '')

    # ---------- 校验 / 错误格式 ----------
    st, body, _ = call('POST', '/v1/item', {'value': 1000001}, token=admin_token)
    step('value=1000001 超上限', '422', st, body, st == 422, '')
    st, body, _ = call('POST', '/v1/item', {'value': 9.9}, token=admin_token)
    step('value=9.9 非整数', '422', st, body, st == 422, '')
    st, body, _ = call('POST', '/v1/item', {'value': '990'}, token=admin_token)
    step('value 为字符串', '422', st, body, st == 422, '')
    st, body, _ = call('POST', '/v1/item', {'value': True}, token=admin_token)
    step('value 为布尔值', '422', st, body, st == 422, '')
    st, body, _ = call('POST', '/v1/item', {}, token=admin_token)
    step('缺少 value', '422', st, body, st == 422, '')
    st, body, _ = call('POST', '/v1/item', {'value': 0}, token=admin_token)
    step('value=0 免费菜品', '201', st, body, st == 201, '')

    st, body, _ = call('POST', '/v1/item', {'value': 990}, token=admin_token, ctype='text/plain')
    step('Content-Type 非 JSON', '415 UNSUPPORTED_MEDIA_TYPE', st, body, st == 415 and body.get('code') == 'UNSUPPORTED_MEDIA_TYPE', '')
    st, body, _ = call('POST', '/v1/item', raw=b'{bad json', token=admin_token)
    step('损坏的 JSON', '400 INVALID_JSON', st, body, st == 400 and body.get('code') == 'INVALID_JSON', '')
    st, body, _ = call('POST', '/v1/item', raw=b'{"value": 990, "value": 1000}', token=admin_token)
    step('JSON 出现重复字段', '400 INVALID_JSON', st, body, st == 400 and body.get('code') == 'INVALID_JSON', '')

    st, body, _ = call('GET', '/v1/item?foo=1', token=admin_token)
    step('未知查询参数', '422 INVALID_REQUEST', st, body, st == 422, '')
    st, body, _ = call('GET', '/v1/item?id=%s&id=%s' % (item1, item1), token=admin_token)
    step('重复 id 查询参数', '422', st, body, st == 422, '')
    st, body, _ = call('GET', '/v1/item?id=', token=admin_token)
    step('空字符串 id', '422', st, body, st == 422, '')
    st, body, _ = call('GET', '/v1/item?id=I9999', token=admin_token)
    step('不存在的记录 id', '404 NOT_FOUND', st, body, st == 404, '')
    st, body, _ = call('DELETE', '/v1/me', token=admin_token)
    step('不支持的方法（DELETE /v1/me）', '405', st, body, st == 405, '')

    passed = sum(1 for c in CASES if c['ok'])
    print('\n合计 %d/%d 通过' % (passed, len(CASES)))

    rows = ''.join(
        "<tr class='%s'><td>%02d</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            'ok' if c['ok'] else 'bad', c['seq'], html.escape(c['op']), html.escape(c['expected']),
            html.escape(str(c['actual'])), 'PASS' if c['ok'] else 'FAIL')
        for c in CASES)
    doc = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>实验五 接口自测报告</title>
<style>body{font-family:"Microsoft YaHei",sans-serif;margin:24px;font-size:13px}
h1{font-size:20px} .sum{margin:8px 0 14px;color:#333}
table{border-collapse:collapse;width:100%%} th,td{border:1px solid #ccc;padding:5px 8px;text-align:left}
th{background:#f0f2f5} tr.ok td:last-child{color:#0a7d32;font-weight:700}
tr.bad td:last-child{color:#c62828;font-weight:700}</style>
<h1>实验五 接口自测报告（API 契约公共部分）</h1>
<div class="sum">项目：food（外卖点餐与配送） · 共 %d 项用例，通过 <b>%d</b> 项</div>
<table><thead><tr><th>#</th><th>测试操作</th><th>预期结果</th><th>实际结果</th><th>判定</th></tr></thead>
<tbody>%s</tbody></table></html>""" % (len(CASES), passed, rows)
    open(args.out, 'w', encoding='utf-8').write(doc)
    print('report ->', args.out)
    return 0 if passed == len(CASES) else 1


if __name__ == '__main__':
    sys.exit(main())
