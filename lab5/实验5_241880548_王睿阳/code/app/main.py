"""实验五 HTTP API 服务（外卖点餐与配送项目 food，公共契约 common-v1）。

仅使用 Python 标准库：http.server.ThreadingHTTPServer + SQLite。
监听 0.0.0.0:8080（可用环境变量 PORT 覆盖）；数据目录 /data（可用 LAB5_DATA_DIR 覆盖）。
"""

import hashlib
import hmac
import json
import math
import os
import re
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

from .store import Store

PROJECT = 'food'
CONTRACT = 'common-v1'
DEFAULT_ROLE = 'customer'
SUPPORTED_ROLES = ('customer', 'merchant', 'courier', 'admin')
ADMIN_DISPLAY_NAME = '课程业务管理员'
MAX_BODY = 1024 * 1024

USERNAME_RE = re.compile(r'[a-z][a-z0-9_.-]{2,31}')
ITEM_ID_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}')
CONTROL_RE = re.compile(r'[\x00-\x1f\x7f]')
SURROGATE_RE = re.compile('[\ud800-\udfff]')

STORE = None  # 由 main() 初始化


class ApiError(Exception):
    """带 HTTP 状态码和机器码的 API 错误。"""

    def __init__(self, status, code, message, challenge=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.challenge = challenge


# ---------------- 校验 ----------------

def has_surrogate(text: str) -> bool:
    """是否包含不成对的代理项码点（不是合法的 Unicode 标量）。"""
    return bool(SURROGATE_RE.search(text))


def valid_username(value) -> bool:
    """用户名校验：3–32 位，小写字母开头，其余可为小写字母、数字和 _ . -。"""
    return isinstance(value, str) and USERNAME_RE.fullmatch(value) is not None


def valid_password(value) -> bool:
    """密码校验：8–128 个 Unicode 标量（按原值，不裁剪）。"""
    return (isinstance(value, str) and 8 <= len(value) <= 128
            and not has_surrogate(value))


def valid_display_name(value) -> bool:
    """显示名校验：1–80 个标量，至少一个非半角空格字符，不含 ASCII 控制字符。"""
    return (isinstance(value, str) and 1 <= len(value) <= 80
            and not has_surrogate(value)
            and bool(value.strip(' '))
            and CONTROL_RE.search(value) is None)


def valid_access_role(value) -> bool:
    """角色名必须在当前项目支持的角色集合内。"""
    return isinstance(value, str) and value in SUPPORTED_ROLES


def valid_status(value) -> bool:
    """账号状态只能是 active 或 disabled。"""
    return value in ('active', 'disabled')


def _no_duplicate_keys(pairs):
    """json.loads 的 object_pairs_hook：检测重复字段并报错。"""
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('duplicate key')
        obj[key] = value
    return obj


def _reject_constant(_text):
    """json.loads 的 parse_constant：拒绝 NaN/Infinity。"""
    raise ValueError('invalid constant')


def hash_password(password: str, salt_hex: str) -> str:
    """PBKDF2-HMAC-SHA256 计算密码哈希（每个账号独立随机盐，100000 次迭代）。"""
    return hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'),
                               bytes.fromhex(salt_hex), 100_000).hex()


def verify_password(password: str, salt_hex: str, expected_hex: str) -> bool:
    """常数时间比较密码哈希。"""
    actual = hash_password(password, salt_hex)
    return hmac.compare_digest(actual, expected_hex)


# ---------------- 请求体校验 ----------------

def validate_credentials_body(body) -> tuple:
    """校验 LoginRequest / bootstrap 的请求体（username、password，禁止未知字段）。"""
    if not isinstance(body, dict):
        raise ApiError(422, 'INVALID_REQUEST', 'request body must be a JSON object')
    for key in body:
        if key not in ('username', 'password'):
            raise ApiError(422, 'INVALID_REQUEST', 'unknown field: %s' % key)
    if 'username' not in body or 'password' not in body:
        raise ApiError(422, 'INVALID_REQUEST', 'username and password are required')
    if not valid_username(body['username']):
        raise ApiError(422, 'INVALID_REQUEST', 'invalid username')
    if not valid_password(body['password']):
        raise ApiError(422, 'INVALID_REQUEST', 'invalid password')
    return body['username'], body['password']


def validate_register_body(body) -> tuple:
    """校验 RegisterRequest（username、password 必填，displayName 可选，禁止未知字段）。"""
    if not isinstance(body, dict):
        raise ApiError(422, 'INVALID_REQUEST', 'request body must be a JSON object')
    for key in body:
        if key not in ('username', 'password', 'displayName'):
            raise ApiError(422, 'INVALID_REQUEST', 'unknown field: %s' % key)
    if 'username' not in body or 'password' not in body:
        raise ApiError(422, 'INVALID_REQUEST', 'username and password are required')
    if not valid_username(body['username']):
        raise ApiError(422, 'INVALID_REQUEST', 'invalid username')
    if not valid_password(body['password']):
        raise ApiError(422, 'INVALID_REQUEST', 'invalid password')
    if 'displayName' in body:
        if not valid_display_name(body['displayName']):
            raise ApiError(422, 'INVALID_REQUEST', 'invalid displayName')
        display = body['displayName']
    else:
        display = body['username']
    return body['username'], body['password'], display


def validate_access_body(body) -> tuple:
    """校验 AccessUpdate（必填 role 和 status，禁止未知字段）。"""
    if not isinstance(body, dict):
        raise ApiError(422, 'INVALID_REQUEST', 'request body must be a JSON object')
    for key in body:
        if key not in ('role', 'status'):
            raise ApiError(422, 'INVALID_REQUEST', 'unknown field: %s' % key)
    if 'role' not in body or 'status' not in body:
        raise ApiError(422, 'INVALID_REQUEST', 'role and status are required')
    if not valid_access_role(body['role']):
        raise ApiError(422, 'INVALID_REQUEST', 'unsupported role')
    if not valid_status(body['status']):
        raise ApiError(422, 'INVALID_REQUEST', 'invalid status')
    return body['role'], body['status']


def validate_item_body(body) -> int:
    """校验 ItemInput：必须是对象且含 value（0–1000000 的整数金额，单位分）。"""
    if not isinstance(body, dict):
        raise ApiError(422, 'INVALID_REQUEST', 'request body must be a JSON object')
    if 'value' not in body:
        raise ApiError(422, 'INVALID_REQUEST', 'value is required')
    value = body['value']
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApiError(422, 'INVALID_REQUEST', 'value must be an integer amount')
    if isinstance(value, float):
        if not math.isfinite(value) or value != int(value):
            raise ApiError(422, 'INVALID_REQUEST', 'value must be an integer amount')
        value = int(value)
    if value < 0 or value > 1_000_000:
        raise ApiError(422, 'INVALID_REQUEST', 'value must be between 0 and 1000000')
    return int(value)


# ---------------- HTTP 处理器 ----------------

class Handler(BaseHTTPRequestHandler):
    """单一路由分发 + JSON 响应。"""

    protocol_version = 'HTTP/1.1'
    server_version = 'campus-eats-api/1.0'

    # ---------- 基础工具 ----------

    def log_message(self, format, *args):  # noqa: A002
        """静默常规访问日志，避免评测输出被噪声淹没。"""

    def _send(self, status, payload=None, extra_headers=None):
        """发送 JSON 响应（payload 为 None 时只发状态行和空正文）。"""
        headers = dict(extra_headers or {})
        if payload is None:
            body = b''
        else:
            body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            headers['Content-Type'] = 'application/json; charset=utf-8'
        try:
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            if body:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _send_error(self, err: ApiError):
        """按统一 Error 结构发送错误响应；401 时按约定带 WWW-Authenticate。"""
        headers = {}
        if err.challenge:
            headers['WWW-Authenticate'] = err.challenge
        self._send(err.status, {'code': err.code, 'message': err.message}, headers)

    def _read_raw_body(self) -> bytes:
        """读取请求正文（Content-Length），超过上限返回 413。"""
        length_text = self.headers.get('Content-Length')
        if length_text is None:
            return b''
        try:
            length = int(length_text)
        except ValueError:
            raise ApiError(400, 'INVALID_JSON', 'invalid Content-Length')
        if length < 0 or length > MAX_BODY:
            raise ApiError(413, 'INVALID_REQUEST', 'request body too large')
        return self.rfile.read(length) if length else b''

    def _parse_json_body(self, raw: bytes):
        """检查 Content-Type 并解析 UTF-8 JSON（重复字段、坏 JSON 返回 400）。"""
        ctype = self.headers.get('Content-Type', '')
        if ctype.split(';')[0].strip().lower() != 'application/json':
            raise ApiError(415, 'UNSUPPORTED_MEDIA_TYPE', 'Content-Type must be application/json')
        try:
            text = raw.decode('utf-8')
        except UnicodeDecodeError:
            raise ApiError(400, 'INVALID_JSON', 'request body is not valid UTF-8')
        try:
            return json.loads(text, object_pairs_hook=_no_duplicate_keys,
                              parse_constant=_reject_constant)
        except (ValueError, RecursionError):
            raise ApiError(400, 'INVALID_JSON', 'request body is not valid JSON')

    def _bearer(self):
        """从 Authorization: Bearer <token> 中取出令牌，格式不对返回 None。"""
        header = self.headers.get('Authorization')
        if not header:
            return None
        parts = header.split(None, 1)
        if len(parts) != 2 or parts[0].lower() != 'bearer':
            return None
        token = parts[1].strip()
        return token or None

    def _require_auth(self):
        """认证：令牌缺失/无效/账号停用统一返回 401 UNAUTHENTICATED（Bearer 挑战）。"""
        token = self._bearer()
        if not token:
            raise ApiError(401, 'UNAUTHENTICATED', 'missing bearer token', challenge='Bearer')
        account = STORE.account_by_token(token)
        if account is None or account['status'] != 'active':
            raise ApiError(401, 'UNAUTHENTICATED', 'invalid or revoked token',
                           challenge='Bearer')
        return account, token

    def _require_admin(self, account):
        """授权：不是业务管理员返回 403 FORBIDDEN。"""
        if account['role'] != 'admin':
            raise ApiError(403, 'FORBIDDEN', 'admin role required')

    @staticmethod
    def _item_query(query: str, need_id: bool) -> str:
        """解析 /v1/item 的查询参数：只允许一个可选的 id，重复/未知/空值返回 422。"""
        pairs = parse_qsl(query, keep_blank_values=True)
        keys = [k for k, _ in pairs]
        if len(keys) != len(set(keys)):
            raise ApiError(422, 'INVALID_REQUEST', 'duplicate query parameter')
        for key in keys:
            if key != 'id':
                raise ApiError(422, 'INVALID_REQUEST', 'unknown query parameter: %s' % key)
        params = dict(pairs)
        if need_id and 'id' not in params:
            raise ApiError(422, 'INVALID_REQUEST', 'id is required')
        if 'id' in params and ITEM_ID_RE.fullmatch(params['id']) is None:
            raise ApiError(422, 'INVALID_REQUEST', 'invalid id')
        return params.get('id')

    # ---------- 路由 ----------

    def _dispatch(self, method: str):
        """分发请求；所有异常都转成契约约定了 code 的 JSON 错误。"""
        try:
            raw = self._read_raw_body()
            parsed = urlsplit(self.path)
            path, query = parsed.path, parsed.query

            if path == '/v1/ready':
                self._only(method, 'GET')
                return self.h_ready()
            if path == '/v1/bootstrap':
                self._only(method, 'POST')
                return self.h_bootstrap(raw)
            if path == '/v1/auth/login':
                self._only(method, 'POST')
                return self.h_login(raw)
            if path == '/v1/auth/logout':
                self._only(method, 'POST')
                return self.h_logout()
            if path == '/v1/me':
                self._only(method, 'GET')
                return self.h_me()
            if path == '/v1/accounts':
                if method == 'POST':
                    return self.h_register(raw)
                if method == 'GET':
                    self._only_query_empty(query)
                    return self.h_list_accounts()
                raise ApiError(405, 'METHOD_NOT_ALLOWED', 'method not allowed')
            match = re.fullmatch(r'/v1/accounts/([^/]+)/access', path)
            if match:
                if method != 'PUT':
                    raise ApiError(405, 'METHOD_NOT_ALLOWED', 'method not allowed')
                self._only_query_empty(query)
                return self.h_update_access(match.group(1), raw)
            if path == '/v1/item':
                if method == 'GET':
                    return self.h_item_get(query)
                if method == 'POST':
                    return self.h_item_create(query, raw)
                if method == 'PATCH':
                    return self.h_item_patch(query, raw)
                if method == 'DELETE':
                    return self.h_item_delete(query)
                raise ApiError(405, 'METHOD_NOT_ALLOWED', 'method not allowed')
            raise ApiError(404, 'NOT_FOUND', 'resource not found')
        except ApiError as err:
            self._send_error(err)
        except Exception:  # noqa: BLE001
            self._send_error(ApiError(500, 'INTERNAL_ERROR', 'internal server error'))

    @staticmethod
    def _only(method: str, expected: str):
        """路径存在但方法不符时返回 405。"""
        if method != expected:
            raise ApiError(405, 'METHOD_NOT_ALLOWED', 'method not allowed')

    @staticmethod
    def _only_query_empty(query: str):
        """这些接口不接受任何查询参数。"""
        if query:
            raise ApiError(422, 'INVALID_REQUEST', 'unexpected query parameter')

    # ---------- 账号相关 ----------

    def h_ready(self):
        """GET /v1/ready：报告就绪状态与项目标识。"""
        initialized = STORE.is_initialized()
        self._send(200, {'ready': True, 'contract': CONTRACT, 'project': PROJECT,
                         'initialized': initialized})

    def h_bootstrap(self, raw):
        """POST /v1/bootstrap：用初始化令牌创建唯一初始管理员。"""
        expected = os.environ.get('COURSE_BOOTSTRAP_TOKEN') or ''
        token = self._bearer()
        if (not expected or not token
                or not hmac.compare_digest(token.encode('utf-8'), expected.encode('utf-8'))):
            raise ApiError(401, 'UNAUTHENTICATED', 'invalid bootstrap token', challenge='Bearer')
        body = self._parse_json_body(raw)
        username, password = validate_credentials_body(body)
        salt = secrets.token_hex(16)
        account, error = STORE.bootstrap(username, ADMIN_DISPLAY_NAME, salt,
                                         hash_password(password, salt))
        if error == 'conflict':
            raise ApiError(409, 'ALREADY_INITIALIZED', 'service already initialized')
        self._send(201, account)

    def h_register(self, raw):
        """POST /v1/accounts：匿名注册默认角色账号。"""
        body = self._parse_json_body(raw)
        username, password, display = validate_register_body(body)
        if not STORE.is_initialized():
            raise ApiError(409, 'NOT_INITIALIZED', 'service not initialized')
        salt = secrets.token_hex(16)
        account, error = STORE.create_account(username, display, DEFAULT_ROLE, salt,
                                              hash_password(password, salt))
        if error == 'taken':
            raise ApiError(409, 'USERNAME_TAKEN', 'username already taken')
        self._send(201, account)

    def h_login(self, raw):
        """POST /v1/auth/login：校验账号密码并签发独立令牌。"""
        body = self._parse_json_body(raw)
        username, password = validate_credentials_body(body)
        row = STORE.get_account_with_secret(username)
        ok = (row is not None and row['status'] == 'active'
              and verify_password(password, row['pw_salt'], row['pw_hash']))
        if not ok:
            raise ApiError(401, 'INVALID_CREDENTIALS', 'invalid username or password',
                           challenge='CourseLogin realm="common-v1"')
        token = secrets.token_urlsafe(32)
        STORE.add_token(token, row['id'])
        self._send(200, {'accessToken': token, 'tokenType': 'Bearer',
                         'user': STORE.get_account(row['id'])})

    def h_me(self):
        """GET /v1/me：返回当前登录账号。"""
        account, _ = self._require_auth()
        self._send(200, account)

    def h_logout(self):
        """POST /v1/auth/logout：撤销当前令牌并返回 204。"""
        _, token = self._require_auth()
        STORE.delete_token(token)
        self._send(204)

    def h_list_accounts(self):
        """GET /v1/accounts：仅管理员可读，按 id 升序返回全部账号。"""
        account, _ = self._require_auth()
        self._require_admin(account)
        self._send(200, {'items': STORE.list_accounts()})

    def h_update_access(self, account_id, raw):
        """PUT /v1/accounts/{id}/access：管理员调整他人角色与状态。"""
        account, _ = self._require_auth()
        self._require_admin(account)
        body = self._parse_json_body(raw)
        role, status = validate_access_body(body)
        target = STORE.get_account(account_id)
        if target is None:
            raise ApiError(404, 'NOT_FOUND', 'account not found')
        if target['id'] == account['id'] or target['id'] == STORE.initial_admin_id():
            raise ApiError(403, 'FORBIDDEN', 'cannot modify self or initial admin')
        updated = STORE.update_access(target['id'], role, status)
        if updated is None:
            raise ApiError(404, 'NOT_FOUND', 'account not found')
        self._send(200, updated)

    # ---------- 业务记录（菜品） ----------

    def h_item_get(self, query):
        """GET /v1/item[?id=...]：查询一条记录或列表（管理员、普通用户均可读）。"""
        self._require_auth()
        item_id = self._item_query(query, need_id=False)
        if item_id is not None:
            item = STORE.get_item(item_id)
            if item is None:
                raise ApiError(404, 'NOT_FOUND', 'item not found')
            self._send(200, item)
            return
        self._send(200, {'items': STORE.list_items()})

    def h_item_create(self, query, raw):
        """POST /v1/item：管理员新增一条菜品价格记录，返回 201 和 id。"""
        account, _ = self._require_auth()
        self._require_admin(account)
        self._item_query(query, need_id=False)
        body = self._parse_json_body(raw)
        value = validate_item_body(body)
        item_id = STORE.create_item(value)
        self._send(201, {'id': item_id})

    def h_item_patch(self, query, raw):
        """PATCH /v1/item?id=...：管理员修改记录金额。"""
        account, _ = self._require_auth()
        self._require_admin(account)
        item_id = self._item_query(query, need_id=True)
        body = self._parse_json_body(raw)
        value = validate_item_body(body)
        updated = STORE.update_item(item_id, value)
        if updated is None:
            raise ApiError(404, 'NOT_FOUND', 'item not found')
        self._send(200, updated)

    def h_item_delete(self, query):
        """DELETE /v1/item?id=...：管理员删除记录，成功返回 204。"""
        account, _ = self._require_auth()
        self._require_admin(account)
        item_id = self._item_query(query, need_id=True)
        if not STORE.delete_item(item_id):
            raise ApiError(404, 'NOT_FOUND', 'item not found')
        self._send(204)

    # ---------- HTTP 方法入口 ----------

    def do_GET(self):  # noqa: N802
        """GET 入口。"""
        self._dispatch('GET')

    def do_POST(self):  # noqa: N802
        """POST 入口。"""
        self._dispatch('POST')

    def do_PUT(self):  # noqa: N802
        """PUT 入口。"""
        self._dispatch('PUT')

    def do_PATCH(self):  # noqa: N802
        """PATCH 入口。"""
        self._dispatch('PATCH')

    def do_DELETE(self):  # noqa: N802
        """DELETE 入口。"""
        self._dispatch('DELETE')


class Server(ThreadingHTTPServer):
    """多线程 HTTP 服务器（daemon 线程，端口可复用）。"""

    daemon_threads = True
    allow_reuse_address = True


def main() -> None:
    """启动 HTTP 服务：监听 0.0.0.0:8080，数据目录 /data。"""
    global STORE
    data_dir = os.environ.get('LAB5_DATA_DIR', '/data')
    port = int(os.environ.get('PORT', '8080'))
    STORE = Store(data_dir)
    server = Server(('0.0.0.0', port), Handler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        STORE.close()


if __name__ == '__main__':
    main()
