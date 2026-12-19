"""SQLite 存储层（实验五：外卖点餐与配送系统 food 的账号与业务记录）。

只用标准库 sqlite3；数据文件位于 /data（可用环境变量 LAB5_DATA_DIR 覆盖，便于本机自测）。
所有读写都经 threading.RLock 串行化，保证并发注册同名用户只有一个成功、
access 修改与令牌撤销、bootstrap 只成功一次等原子性。
"""

import os
import sqlite3
import threading

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    k TEXT PRIMARY KEY,
    v TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS counters (
    name TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL,
    status TEXT NOT NULL,
    pw_salt TEXT NOT NULL,
    pw_hash TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token TEXT PRIMARY KEY,
    account_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY,
    value INTEGER NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0
);
"""


class Store:
    """账户、令牌、业务记录（菜品）与初始化标记的持久化。"""

    def __init__(self, data_dir: str) -> None:
        """在 data_dir 下创建/打开 SQLite 文件并建表。"""
        os.makedirs(data_dir, exist_ok=True)
        self.db_path = os.path.join(data_dir, 'lab5.sqlite3')
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False,
                                     isolation_level=None, timeout=30)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute('PRAGMA journal_mode=WAL')
        self._conn.execute('PRAGMA synchronous=NORMAL')
        self._conn.executescript(SCHEMA)

    def close(self) -> None:
        """关闭数据库连接。"""
        with self._lock:
            self._conn.close()

    # ---------- 内部工具 ----------

    def _next_id(self, name: str, prefix: str) -> str:
        """在已持有锁与事务时分配下一个自增 ID（不复用已删除的号）。"""
        row = self._conn.execute('SELECT value FROM counters WHERE name=?', (name,)).fetchone()
        value = (row['value'] if row else 0) + 1
        self._conn.execute(
            'INSERT INTO counters(name, value) VALUES(?, ?) '
            'ON CONFLICT(name) DO UPDATE SET value=excluded.value', (name, value))
        return '%s%04d' % (prefix, value)

    def _account_row(self, row) -> dict:
        """把 accounts 行转换为公开字段字典（不含密码哈希）。"""
        return {
            'id': row['id'],
            'username': row['username'],
            'displayName': row['display_name'],
            'role': row['role'],
            'status': row['status'],
        }

    # ---------- 初始化（bootstrap） ----------

    def is_initialized(self) -> bool:
        """是否已创建初始管理员。"""
        with self._lock:
            row = self._conn.execute("SELECT v FROM meta WHERE k='initialized'").fetchone()
            return bool(row and row['v'] == '1')

    def account_count(self) -> int:
        """账号总数。"""
        with self._lock:
            return self._conn.execute('SELECT COUNT(*) AS c FROM accounts').fetchone()['c']

    def bootstrap(self, username: str, display_name: str, salt: str, pw_hash: str):
        """原子创建初始管理员并写入初始化标记。

        返回 (account_dict, None)；若已初始化或数据区已有账号，返回 (None, 'conflict')。
        """
        with self._lock:
            self._conn.execute('BEGIN IMMEDIATE')
            try:
                row = self._conn.execute("SELECT v FROM meta WHERE k='initialized'").fetchone()
                count = self._conn.execute('SELECT COUNT(*) AS c FROM accounts').fetchone()['c']
                if (row and row['v'] == '1') or count > 0:
                    self._conn.execute('ROLLBACK')
                    return None, 'conflict'
                account_id = self._next_id('account', 'u')
                self._conn.execute(
                    'INSERT INTO accounts(id, username, display_name, role, status, pw_salt, pw_hash) '
                    "VALUES(?, ?, ?, 'admin', 'active', ?, ?)",
                    (account_id, username, display_name, salt, pw_hash))
                self._conn.execute(
                    "INSERT INTO meta(k, v) VALUES('initialized', '1') "
                    "ON CONFLICT(k) DO UPDATE SET v='1'")
                self._conn.execute(
                    "INSERT INTO meta(k, v) VALUES('initial_admin_id', ?) "
                    'ON CONFLICT(k) DO UPDATE SET v=excluded.v', (account_id,))
                self._conn.execute('COMMIT')
                return self.get_account(account_id), None
            except Exception:
                self._conn.execute('ROLLBACK')
                raise

    # ---------- 账号 ----------

    def create_account(self, username: str, display_name: str, role: str,
                       salt: str, pw_hash: str):
        """注册普通账号；用户名已存在（含 disabled）返回 (None, 'taken')。"""
        with self._lock:
            self._conn.execute('BEGIN IMMEDIATE')
            try:
                exists = self._conn.execute(
                    'SELECT 1 FROM accounts WHERE username=?', (username,)).fetchone()
                if exists:
                    self._conn.execute('ROLLBACK')
                    return None, 'taken'
                account_id = self._next_id('account', 'u')
                self._conn.execute(
                    'INSERT INTO accounts(id, username, display_name, role, status, pw_salt, pw_hash) '
                    "VALUES(?, ?, ?, ?, 'active', ?, ?)",
                    (account_id, username, display_name, role, salt, pw_hash))
                self._conn.execute('COMMIT')
                return self.get_account(account_id), None
            except Exception:
                self._conn.execute('ROLLBACK')
                raise

    def get_account(self, account_id: str):
        """按 id 取公开账号字段，不存在返回 None。"""
        with self._lock:
            row = self._conn.execute('SELECT * FROM accounts WHERE id=?', (account_id,)).fetchone()
            return self._account_row(row) if row else None

    def get_account_with_secret(self, username: str):
        """按用户名取含密码盐与哈希的内部行，不存在返回 None。"""
        with self._lock:
            row = self._conn.execute(
                'SELECT * FROM accounts WHERE username=?', (username,)).fetchone()
            return dict(row) if row else None

    def list_accounts(self) -> list:
        """全部账号（含停用），按 id 的 ASCII 字典序升序。"""
        with self._lock:
            rows = self._conn.execute('SELECT * FROM accounts').fetchall()
            items = [self._account_row(r) for r in rows]
            items.sort(key=lambda a: a['id'])
            return items

    def initial_admin_id(self):
        """初始管理员账号 id（未初始化时为 None）。"""
        with self._lock:
            row = self._conn.execute("SELECT v FROM meta WHERE k='initial_admin_id'").fetchone()
            return row['v'] if row else None

    def update_access(self, account_id: str, role: str, status: str):
        """原子更新账号角色与状态；有实际变化时撤销该账号全部令牌。

        返回更新后的公开字段；账号不存在返回 None。
        """
        with self._lock:
            self._conn.execute('BEGIN IMMEDIATE')
            try:
                row = self._conn.execute(
                    'SELECT * FROM accounts WHERE id=?', (account_id,)).fetchone()
                if row is None:
                    self._conn.execute('ROLLBACK')
                    return None
                changed = (row['role'] != role) or (row['status'] != status)
                if changed:
                    self._conn.execute(
                        'UPDATE accounts SET role=?, status=? WHERE id=?',
                        (role, status, account_id))
                    self._conn.execute('DELETE FROM tokens WHERE account_id=?', (account_id,))
                self._conn.execute('COMMIT')
                return self.get_account(account_id)
            except Exception:
                self._conn.execute('ROLLBACK')
                raise

    # ---------- 令牌 ----------

    def add_token(self, token: str, account_id: str) -> None:
        """登记登录令牌。"""
        with self._lock:
            self._conn.execute('INSERT INTO tokens(token, account_id) VALUES(?, ?)',
                               (token, account_id))

    def account_by_token(self, token: str):
        """按令牌取公开账号字段（令牌不存在或账号不存在返回 None）。"""
        with self._lock:
            row = self._conn.execute(
                'SELECT a.* FROM tokens t JOIN accounts a ON a.id = t.account_id '
                'WHERE t.token=?', (token,)).fetchone()
            return self._account_row(row) if row else None

    def delete_token(self, token: str) -> None:
        """登出：仅撤销该令牌。"""
        with self._lock:
            self._conn.execute('DELETE FROM tokens WHERE token=?', (token,))

    # ---------- 业务记录（菜品） ----------

    def create_item(self, value: int) -> str:
        """新增一条业务记录，返回新 ID。"""
        with self._lock:
            self._conn.execute('BEGIN IMMEDIATE')
            try:
                item_id = self._next_id('item', 'I')
                self._conn.execute(
                    'INSERT INTO items(id, value, deleted) VALUES(?, ?, 0)', (item_id, value))
                self._conn.execute('COMMIT')
                return item_id
            except Exception:
                self._conn.execute('ROLLBACK')
                raise

    def get_item(self, item_id: str):
        """按 id 取未删除记录，返回 {'id','value'} 或 None。"""
        with self._lock:
            row = self._conn.execute(
                'SELECT id, value FROM items WHERE id=? AND deleted=0', (item_id,)).fetchone()
            return {'id': row['id'], 'value': row['value']} if row else None

    def list_items(self) -> list:
        """全部未删除记录。"""
        with self._lock:
            rows = self._conn.execute(
                'SELECT id, value FROM items WHERE deleted=0').fetchall()
            return [{'id': r['id'], 'value': r['value']} for r in rows]

    def update_item(self, item_id: str, value: int):
        """修改未删除记录的 value，返回更新后的记录；不存在返回 None。"""
        with self._lock:
            self._conn.execute('BEGIN IMMEDIATE')
            try:
                row = self._conn.execute(
                    'SELECT id FROM items WHERE id=? AND deleted=0', (item_id,)).fetchone()
                if row is None:
                    self._conn.execute('ROLLBACK')
                    return None
                self._conn.execute('UPDATE items SET value=? WHERE id=?', (value, item_id))
                self._conn.execute('COMMIT')
                return {'id': item_id, 'value': value}
            except Exception:
                self._conn.execute('ROLLBACK')
                raise

    def delete_item(self, item_id: str) -> bool:
        """逻辑删除一条记录；不存在或已删除返回 False。"""
        with self._lock:
            self._conn.execute('BEGIN IMMEDIATE')
            try:
                row = self._conn.execute(
                    'SELECT id FROM items WHERE id=? AND deleted=0', (item_id,)).fetchone()
                if row is None:
                    self._conn.execute('ROLLBACK')
                    return False
                self._conn.execute('UPDATE items SET deleted=1 WHERE id=?', (item_id,))
                self._conn.execute('COMMIT')
                return True
            except Exception:
                self._conn.execute('ROLLBACK')
                raise
