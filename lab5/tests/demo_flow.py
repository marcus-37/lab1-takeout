"""实验五 接口自测演示：按报告要求的三个场景记录请求与响应（生成 HTML，供报告截图）。

场景：空库初始化与登录 / 普通账号与权限 / 业务记录与权限。
令牌与密码在输出中已遮蔽为 ***。
"""
import argparse
import html
import json
import urllib.error
import urllib.request

CASES = []
BASE = ''


def call(method, path, body=None, token=None):
    data = json.dumps(body, ensure_ascii=False).encode('utf-8') if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    if data is not None:
        req.add_header('Content-Type', 'application/json')
    if token:
        req.add_header('Authorization', 'Bearer ' + token)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            text = r.read().decode('utf-8')
            return r.status, (json.loads(text) if text else None)
    except urllib.error.HTTPError as e:
        text = e.read().decode('utf-8')
        return e.code, (json.loads(text) if text else None)


def mask(obj):
    """遮蔽令牌与密码类字段。"""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in ('accessToken', 'password'):
                out[k] = '***'
            else:
                out[k] = mask(v)
        return out
    if isinstance(obj, list):
        return [mask(x) for x in obj]
    return obj


def rec(scene, op, req_text, status, body, expect_ok):
    shown = json.dumps(mask(body), ensure_ascii=False)
    CASES.append({'scene': scene, 'op': op, 'req': req_text, 'status': status,
                  'body': shown, 'ok': expect_ok})
    print(('PASS ' if expect_ok else 'FAIL '), op, status, shown[:160])


def main():
    global BASE
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='http://127.0.0.1:8080')
    ap.add_argument('--token', required=True)
    ap.add_argument('--out', default='demo.html')
    args = ap.parse_args()
    BASE = args.base.rstrip('/')
    tok = args.token

    sc = '① 空库初始化与登录'
    st, b = call('GET', '/v1/ready')
    rec(sc, 'GET /v1/ready（初始化前）', 'GET /v1/ready', st, b,
        st == 200 and b['initialized'] is False)
    st, admin = call('POST', '/v1/bootstrap', {'username': 'course_admin', 'password': 'Course#2027'}, token=tok)
    rec(sc, '创建初始管理员', 'POST /v1/bootstrap（Authorization: Bearer ***）', st, admin,
        st == 201 and admin['role'] == 'admin' and admin['displayName'] == '课程业务管理员')
    st, b = call('GET', '/v1/ready')
    rec(sc, 'GET /v1/ready（初始化后）', 'GET /v1/ready', st, b,
        st == 200 and b['initialized'] is True)
    st, login = call('POST', '/v1/auth/login', {'username': 'course_admin', 'password': 'Course#2027'})
    rec(sc, '管理员登录', 'POST /v1/auth/login {"username":"course_admin","password":"***"}', st, login,
        st == 200 and login['tokenType'] == 'Bearer')
    admin_token = login['accessToken']
    st, me = call('GET', '/v1/me', token=admin_token)
    rec(sc, '查询当前身份（/v1/me）', 'GET /v1/me', st, me,
        st == 200 and me == admin == login['user'])
    rec(sc, '核对三次返回的账号信息', 'bootstrap 响应 == login.user == /v1/me', 200,
        {'bootstrap': admin, 'login.user': login['user'], 'me': me},
        admin == login['user'] == me)

    sc = '② 普通账号与权限'
    st, member = call('POST', '/v1/accounts', {'username': 'lab_member', 'password': 'Member#2027'})
    rec(sc, '注册普通账号', 'POST /v1/accounts {"username":"lab_member","password":"***"}', st, member,
        st == 201 and member['role'] == 'customer')
    st, b = call('POST', '/v1/accounts', {'username': 'lab_member', 'password': 'Member#2027'})
    rec(sc, '重复注册', 'POST /v1/accounts（同名）', st, b,
        st == 409 and b['code'] == 'USERNAME_TAKEN')
    st, b = call('POST', '/v1/accounts', {'username': 'evil', 'password': 'Evil#2027x', 'role': 'admin'})
    rec(sc, '注册时自报 role=admin', 'POST /v1/accounts {"username":"evil","password":"***","role":"admin"}', st, b,
        st == 422 and b['code'] == 'INVALID_REQUEST')
    st, mlogin = call('POST', '/v1/auth/login', {'username': 'lab_member', 'password': 'Member#2027'})
    rec(sc, '普通账号登录', 'POST /v1/auth/login {"username":"lab_member","password":"***"}', st, mlogin,
        st == 200 and mlogin['user']['role'] == 'customer')
    member_token = mlogin['accessToken']
    st, b = call('GET', '/v1/accounts', token=member_token)
    rec(sc, '普通账号读账号列表', 'GET /v1/accounts（普通账号令牌）', st, b,
        st == 403 and b['code'] == 'FORBIDDEN')
    st, b = call('GET', '/v1/accounts')
    rec(sc, '未带令牌读账号列表', 'GET /v1/accounts（无令牌）', st, b,
        st == 401 and b['code'] == 'UNAUTHENTICATED')
    st, b = call('GET', '/v1/accounts', token=admin_token)
    rec(sc, '管理员读账号列表', 'GET /v1/accounts（管理员令牌）', st, b, st == 200 and len(b['items']) == 2)

    sc = '③ 业务记录与权限'
    st, b = call('POST', '/v1/item', {'value': 990}, token=admin_token)
    rec(sc, '管理员新增 990 分菜品', 'POST /v1/item {"value":990}', st, b, st == 201)
    item1 = b['id']
    st, b = call('POST', '/v1/item', {'value': 350}, token=admin_token)
    rec(sc, '管理员新增 350 分菜品', 'POST /v1/item {"value":350}', st, b, st == 201)
    item2 = b['id']
    st, b = call('PATCH', '/v1/item?id=' + item1, {'value': 1200}, token=member_token)
    rec(sc, '普通账号尝试修改金额', 'PATCH /v1/item?id=%s {"value":1200}（普通账号）' % item1, st, b,
        st == 403 and b['code'] == 'FORBIDDEN')
    st, b = call('GET', '/v1/item?id=' + item1, token=admin_token)
    rec(sc, '被拒后原值不变', 'GET /v1/item?id=' + item1, st, b, st == 200 and b['value'] == 990)
    st, b = call('PATCH', '/v1/item?id=' + item1, {'value': 1200}, token=admin_token)
    rec(sc, '管理员修改为 1200', 'PATCH /v1/item?id=%s {"value":1200}（管理员）' % item1, st, b,
        st == 200 and b['value'] == 1200)
    st, b = call('DELETE', '/v1/item?id=' + item2, token=admin_token)
    rec(sc, '管理员删除第二条', 'DELETE /v1/item?id=' + item2, st, b, st == 204)
    st, b = call('GET', '/v1/item?id=' + item2, token=admin_token)
    rec(sc, '查询已删除记录', 'GET /v1/item?id=' + item2, st, b, st == 404 and b['code'] == 'NOT_FOUND')
    st, b = call('GET', '/v1/item', token=admin_token)
    rec(sc, '列表只剩第一条且金额 1200', 'GET /v1/item', st, b,
        st == 200 and b['items'] == [{'id': item1, 'value': 1200}])
    st, b = call('POST', '/v1/bootstrap', {'username': 'x_admin', 'password': 'X#2027pass'}, token=tok)
    rec(sc, '已初始化后重复 bootstrap', 'POST /v1/bootstrap（初始化令牌）', st, b,
        st == 409 and b['code'] == 'ALREADY_INITIALIZED')

    passed = sum(1 for c in CASES if c['ok'])
    print('合计 %d/%d 通过' % (passed, len(CASES)))

    rows = []
    for i, c in enumerate(CASES, 1):
        rows.append(
            "<tr class='%s'><td>%02d</td><td>%s</td><td><b>%s</b><br><code>%s</code></td>"
            "<td><b>%s</b><br><code>%s</code></td><td>%s</td></tr>" % (
                'ok' if c['ok'] else 'bad', i, html.escape(c['scene']), html.escape(c['op']),
                html.escape(c['req']), c['status'], html.escape(c['body']), 'PASS' if c['ok'] else 'FAIL'))
    doc = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>实验五 接口自测</title>
<style>body{font-family:"Microsoft YaHei",sans-serif;margin:20px;font-size:12px;color:#152d46}
h1{font-size:19px} table{border-collapse:collapse;width:100%%}
th,td{border:1px solid #c9d6e3;padding:4px 7px;text-align:left;vertical-align:top}
th{background:#eaf1f8} code{font-family:Consolas,monospace;font-size:11px;word-break:break-all}
tr.ok td:last-child{color:#0a7d32;font-weight:700} tr.bad td:last-child{color:#c62828;font-weight:700}
.sum{margin:6px 0 12px;font-size:14px}</style>
<h1>实验五 接口自测（请求 / 响应实录，令牌与密码已遮蔽为 ***）</h1>
<div class="sum">项目：food · 共 %d 项，通过 <b>%d</b> 项</div>
<table><thead><tr><th>#</th><th>场景</th><th>操作与请求</th><th>响应（状态 / 正文）</th><th>判定</th></tr></thead>
<tbody>%s</tbody></table></html>""" % (len(CASES), passed, ''.join(rows))
    open(args.out, 'w', encoding='utf-8').write(doc)
    print('report ->', args.out)
    return 0 if passed == len(CASES) else 1


if __name__ == '__main__':
    raise SystemExit(main())
