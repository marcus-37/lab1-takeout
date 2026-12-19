# 实验五 API 设计与 Docker 容器化

项目名称：外卖点餐与配送系统（food）
学号：241880548　姓名：王睿阳　日期：2026-12-20

## 一、项目概况

- **所选题目**：外卖点餐与配送（`food`）。项目标识 `project=food`，注册默认角色 `customer`，业务管理员 `admin`，另支持题目列出的可选角色 `merchant`、`courier`。
- **开发语言与运行方式**：Python 3.12，只使用标准库（`http.server`、`sqlite3`、`json`、`hashlib`、`hmac`、`secrets`），因此离线镜像构建不需要任何第三方 wheel；服务入口 `python -m app.main`，监听 `0.0.0.0:8080`。
- **数据存储**：SQLite 单文件数据库，路径 `/data/lab5.sqlite3`（`/data` 为数据卷）。表：`accounts`（账号、盐与密码哈希）、`tokens`（登录令牌）、`items`（业务记录/菜品价格）、`meta`（初始化标记与初始管理员 id）、`counters`（账号/记录自增序号，删除后不复用）。
- **前序实验已实现的功能**：实验一/二给出了四类角色、菜品与价格快照、订单状态机等需求与设计；实验三用 PySide6 + SQLite 实现了桌面版「校园食光」系统（`campus_eats`，含 models/services/repositories/ui 四层）。本实验在 `lab5/code/app/` 中把同一套业务规则（金额以「分」为单位的整数、菜品单价范围、`customer`/`admin` 角色命名、权限分离）以 HTTP API 的形式独立实现，并提供容器化交付。

## 二、API 设计与实现

### 1 以 POST /v1/item 为例

- **value 对应的业务字段**：菜品（`items`）的**每份单价**，单位「分」：`{"value":990}` 表示 9.90 元/份；`0` 表示免费菜品；取值范围 0～1000000（0～10000 元），只接受数值为整数的 JSON 数字（`990` 与 `990.0` 等价，`9.9`、`"990"`、`true` 均拒绝）。
- **其余参数怎样补齐**：客户端只提交 `value`。服务端补：记录 ID（`counters` 自增生成 `I0001`、`I0002`…，格式符合 `^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`，删除后不复用）、默认店铺（「校园食光·默认店铺」）、菜名（由 ID 生成，如「菜品 I0001」）、初始库存（50 份）。这些字段保存在业务库中，公共接口只暴露 `id` 与 `value`，与实验一 REQ-004「菜品包含名称、价格、每日份数」的模型一致。修改（PATCH）只改单价，保留 ID 与其余关联。
- **HTTP 入口如何复用已有业务逻辑**：

```
POST /v1/item  {"value":990}
  → main.py: 认证(Bearer) → 授权(role=admin) → 校验(JSON、value)
  → Store.create_item(value)      # 事务：counters +1 → INSERT items(id, value)
  → 201 {"id":"I0001"}
```

`main.py` 只负责 HTTP 的解析、鉴权顺序（401 → 403 → 422）、参数校验和错误码映射；真正的业务操作（分配 ID、落库、事务原子性）在 `store.py` 中完成——与实验三中「ui 层不写业务、services/repositories 承担业务」的分层一致。失败的典型情形：缺少 `value`、类型错误、超范围返回 422 INVALID_REQUEST；普通用户（customer）调用返回 403 FORBIDDEN；非 JSON Content-Type 返回 415；坏 JSON 或重复字段返回 400。

请求 / 响应示例：

```
POST /v1/item HTTP/1.1
Authorization: Bearer <accessToken>
Content-Type: application/json

{"value":990}

HTTP/1.1 201 Created
Content-Type: application/json; charset=utf-8
{"id":"I0001"}
```

### 2 另选一个业务动作（设计，未实现）

选择「**顾客提交订单**」——外卖点餐系统最核心的动作（对应实验一 REQ-008/009/024）：

| 项 | 内容 |
| --- | --- |
| 谁能调用 | 已登录的注册默认角色 `customer`（其他角色 403） |
| 方法与路径 | `POST /v1/orders` |
| 输入 | `{"dishId":"I0001","qty":2,"buildingCode":"A01","phone":"13800000001","remark":"少辣","submitToken":"<一次性令牌>"}` |
| 成功响应 | `201 {"orderId":"D0007","status":"待支付","unitPrice":1200,"payAmount":2600,"deliveryFee":200}`（金额分；提交时写入价格快照） |
| 失败情况 | ① 未登录或令牌无效 → 401 UNAUTHENTICATED；② 非顾客角色 → 403 FORBIDDEN；③ `qty` 不是 1–99 的整数、楼栋不在配送范围、电话格式错误 → 422 INVALID_REQUEST；④ 菜品不存在或已下架 → 404 NOT_FOUND；⑤ 库存不足 → 409 OUT_OF_STOCK（正文带 `available`）；⑥ 同一 `submitToken` 重复提交 → 返回首次订单（幂等，201 或 200） |

提交订单时服务端在同一个事务里校验库存、预占份数、按提交时刻价格固化明细快照——这正是实验一追问出来的规则（改价只影响之后的新订单），也是实验二类图中 `OrderItem` 保存 `unitPriceFen` 的落地方式。

### 3 8 个账号操作与 5 个记录操作的实现要点

| 操作 | 要点 |
| --- | --- |
| GET /v1/ready | 返回 `{ready, contract:"common-v1", project:"food", initialized}` 四个字段 |
| POST /v1/bootstrap | 只认环境变量 `COURSE_BOOTSTRAP_TOKEN`（常量时间比较），错误/缺失 401 + `WWW-Authenticate: Bearer`；已初始化 409 ALREADY_INITIALIZED；创建初始管理员（显示名固定「课程业务管理员」）与初始化标记在同一事务中提交 |
| POST /v1/accounts | 未初始化 409 NOT_INITIALIZED；用户名唯一（停用账号也占用）→ 409 USERNAME_TAKEN；角色取 `customer`；携带 `role`/`status` 等未知字段 → 422；并发同名注册恰好一个 201 |
| POST /v1/auth/login | 用户名/密码/停用统一 401 INVALID_CREDENTIALS（带 `WWW-Authenticate` 挑战头）；每次登录签发不同令牌（`secrets.token_urlsafe(32)`） |
| GET /v1/me | 有效令牌返回账号五个公开字段 |
| POST /v1/auth/logout | 只撤销本次令牌，204 空正文；已登出令牌再次使用 401 |
| GET /v1/accounts | 仅 admin；含停用账号；按 id 的 ASCII 升序；只含 `items` 字段 |
| PUT /v1/accounts/{id}/access | 完整提交 role + status；修改本人或初始管理员 403；目标不存在 404；不支持的角色 422；有实际变化则撤销目标账号全部令牌（同值提交则令牌保持有效） |
| POST/GET/PATCH/DELETE /v1/item | 管理员可写、customer 可读；`id` 为查询参数，重复/未知/空值 422；删除 204 空正文；删除后再查 404 |

## 三、Docker 构建与运行

### 1 Dockerfile

```dockerfile
# 实验五 外卖点餐与配送（food）HTTP API 镜像
# 只用 Python 标准库，无第三方依赖，因此无需联网 pip 安装
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

# 只复制业务代码（app/main.py 为入口，监听 0.0.0.0:8080）
COPY app/ ./app/

# 创建普通用户与可写的数据目录（SQLite 数据文件放在 /data）
RUN useradd --create-home appuser \
    && mkdir -p /data \
    && chown appuser:appuser /data

USER appuser
VOLUME ["/data"]
EXPOSE 8080

# 默认启动命令：python -m app.main
CMD ["python", "-m", "app.main"]
```

- **基础镜像**：`python:3.12-slim`（评测机 `images.json` 中提供，`linux/amd64`）。
- **依赖安装**：项目只用标准库 → 不需要 `pip install`，`requirements.txt` 只有注释说明；`wheels/` 下只有一份 `README.txt` 说明无第三方依赖。构建过程完全不访问网络，`docker build --network=none --pull=false` 也能成功。
- **默认启动命令**：`CMD ["python", "-m", "app.main"]`，`app/main.py` 的 `main()` 启动 `ThreadingHTTPServer(('0.0.0.0', 8080))`，因此容器外可访问。
- **服务监听端口**：8080（`EXPOSE 8080`；评测机负责映射到本机回环端口，初始化令牌由评测机通过 `-e COURSE_BOOTSTRAP_TOKEN` 注入）。
- **/data 的用途**：SQLite 数据库文件 `lab5.sqlite3` 所在目录（VOLUME），保存账号、令牌、业务记录与初始化标记；删除并重建容器后，复用同一数据卷仍能读回全部数据（对应 P5 同卷重建）。

### 2 离线依赖与源码 ZIP 内容

本服务**没有第三方依赖**，不需要执行 `pip download`。如果将来引入第三方依赖，手册给出的离线下载命令是：

```bash
docker run --rm --platform linux/amd64 --user "$(id -u):$(id -g)" \
  -v "$PWD:/src" -w /src python:3.12-slim \
  python -m pip download --only-binary=:all: --no-cache-dir -r requirements.txt -d wheels
```

提交的 `code/` 目录（构建上下文）包含的文件：

```
code/
├── Dockerfile
├── .dockerignore          # 排除 .git、__pycache__、*.sqlite3、data/ 等
├── requirements.txt       # 无第三方依赖（仅注释）
├── wheels/README.txt      # 说明无需离线 wheel
└── app/
    ├── __init__.py
    ├── main.py            # HTTP 入口：路由、鉴权、校验、错误映射
    └── store.py           # SQLite 存储与业务操作（事务、原子性）
```

### 3 构建与启动命令

```bash
# 生成本次实验的初始化令牌
COURSE_BOOTSTRAP_TOKEN=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
export COURSE_BOOTSTRAP_TOKEN
base='http://127.0.0.1:8080'
# 离线构建镜像（上下文为 code/ 目录）
docker build --network=none --pull=false --platform linux/amd64 -t course-api:lab .
# 启动容器，挂载数据卷并把初始化令牌通过环境变量注入
docker run -d --name course-lab -p 127.0.0.1:8080:8080 \
  --mount source=course-data,target=/data -e COURSE_BOOTSTRAP_TOKEN course-api:lab
# 查看容器并做就绪检查
docker ps
docker logs course-lab
curl -i -w '\n' --retry 5 --retry-connrefused "$base/v1/ready"
```

### 4 实际运行与就绪检查结果

本机是 Windows 环境，没有安装 Docker（WSL Ubuntu 中也没有 docker 命令），因此未能在这台机器上执行 `docker build`。为了验证**同一份 `app/` 代码**，用与容器默认命令等价的方式在本机启动：

```
set COURSE_BOOTSTRAP_TOKEN=<随机 43 字符令牌>
set LAB5_DATA_DIR=<临时空目录>      # 容器里对应 /data
py -3.12 -m app.main                # 监听 0.0.0.0:8080，与 Dockerfile 的 CMD 相同
```

就绪检查（空库启动）：

```
GET http://127.0.0.1:8080/v1/ready
200 {"ready":true,"contract":"common-v1","project":"food","initialized":false}
```

评测平台上的 Docker 构建：Dockerfile 只使用 `python:3.12-slim` 中自带的命令（`useradd`、`mkdir`、`chown`），不联网、不装包，`/bin/chmod` 等工具齐全，`linux/amd64` 下可直接构建。可用的自测由离线公开评测器完成（见下一节）。

## 四、接口自测

### 1 离线公开评测器（lab5.py --port 8080）

使用课程提供的离线公开评测器 `lab5.py` 连接本机服务（`--port 8080`）运行：`SET`、`P0`–`P5` **6/6 PASS**。其中 P5「同卷重建与读回」由自测脚本在评测器提示时自动重启服务（停止后使用同一数据目录、同一令牌、同一端口重新启动）并输入 `YES` 完成；评测器确认重建后 `initialized` 仍为 `true`，管理员、普通账号与业务记录（第一条 1200 分）均读回成功。

![图 1 离线公开评测器结果（1/2）：SET、P0–P3 全部 PASS](build/img/shot_judge_1.png){w=88%}

![图 1（续）P4、P5：修改删除与同卷重建](build/img/shot_judge_2.png){w=88%}

### 2 接口自测实录（22 项，覆盖报告要求的三个场景）

`tests/demo_flow.py` 对空库服务依次执行下列操作并记录请求与响应（令牌、密码遮蔽为 `***`），生成 HTML 后截图（图 2）：

| 场景 | 测试操作 | 预期结果 | 实际结果 |
| --- | --- | --- | --- |
| 空库初始化与登录 | 初始化前 `GET /v1/ready` | `initialized:false` | `{"ready":true,"contract":"common-v1","project":"food","initialized":false}` |
| | `POST /v1/bootstrap` 创建管理员 | 201，admin / 课程业务管理员 | 201，`role:admin`，`displayName:课程业务管理员` |
| | 初始化后 `GET /v1/ready` | `initialized:true` | `initialized:true` |
| | 管理员登录 | 200，返回 accessToken 与 user | 200，`tokenType:"Bearer"`，user 五字段 |
| | `GET /v1/me` | 与 bootstrap、login.user 逐项一致 | 三者完全相同（表第 6 行核对） |
| 普通账号与权限 | 注册 `lab_member` | 201，`role:customer` | 201，`role:customer` |
| | 同名重复注册 | 409 `USERNAME_TAKEN` | 409 `USERNAME_TAKEN` |
| | 注册时夹带 `role:admin` | 422 `INVALID_REQUEST` | 422 `INVALID_REQUEST` |
| | 普通账号 `GET /v1/accounts` | 403 `FORBIDDEN` | 403 `FORBIDDEN` |
| | 无令牌 `GET /v1/accounts` | 401 `UNAUTHENTICATED` | 401 `UNAUTHENTICATED` |
| 业务记录与权限 | 管理员新增 990 / 350 分菜品 | 各有 201 与不同 ID | `I0001` / `I0002` |
| | 普通账号 PATCH 改价 1200 | 403 `FORBIDDEN`，原值不变 | 403，再查仍为 990 |
| | 管理员 PATCH 改价 1200 | 200，`value:1200` | 200，`{"id":"I0001","value":1200}` |
| | 管理员 DELETE 第二条 | 204 空正文 | 204 |
| | 再查已删除记录 | 404 `NOT_FOUND` | 404 `NOT_FOUND` |
| | 删除后列表 | 只剩第一条、1200 分 | `{"items":[{"id":"I0001","value":1200}]}` |

![图 2 接口自测实录：空库初始化与登录 / 普通账号与权限 / 业务记录与权限（22/22）](build/img/shot_demo_1.png){w=100%}

### 3 契约补充用例（64 项）

`tests/api_selftest.py` 进一步覆盖了契约中的异常分支，64/64 通过，包括：**415**（Content-Type 非 JSON）、**400**（坏 JSON、JSON 重复字段）、**422**（缺字段、类型错误、未知字段、不支持的角色、未知/重复/空查询参数、超范围 value）、**409**（重复注册、未初始化注册、重复 bootstrap）、**403**（普通账号写、管理员修改自己）、**404**（记录/账号不存在）、**204**（删除/登出空正文）、**401**（无令牌/错令牌/已撤销令牌，带 `WWW-Authenticate: Bearer`；错密登录带挑战头）等。

![图 3 契约补充用例（64/64）](build/img/shot_selftest_1.png){w=96%}

### 4 并发正确性

`tests/concurrency_check.py` 的实测输出：

```
bootstrap race: 1 x201, 7 x409 -> PASS
register race: 1 x201, 9 x409 -> PASS
item race: 30 ids, unique 30 -> PASS
logout race: [204, 401, 401, 401, 401] -> PASS
```

说明：并发注册同名用户名恰好一个成功；并发 bootstrap 恰好一个成功；并发新增 30 条记录 ID 互不重复；同一令牌并发登出只撤销一次（其余 401）。这是在服务端用「全局 `threading.RLock` + SQLite `BEGIN IMMEDIATE` 事务」保证的。

## 五、问题记录与结果分析

1. **本机没有 Docker**：Windows 主系统无 Docker，WSL Ubuntu 也没有 docker 命令，无法在本机做 `docker build`。处理：Dockerfile 选用评测机提供的 `python:3.12-slim`，只用镜像自带命令且不联网；用与 `CMD` 完全相同的 `python -m app.main` 在 Python 3.12 下运行同一份代码，通过离线公开评测器 6/6 与 64 项自测验证接口。复测结果：全部通过。
2. **204 响应不能带正文**：通用 JSON 响应工具会给 204 也输出正文，评测器会判定「应返回空正文」。处理：204 单独走空正文分支，`Content-Length: 0` 且无 `Transfer-Encoding`；评测器 P1（登出）与 P4（删除）通过。
3. **JSON 重复字段要 400**：Python `json.loads` 默认后值覆盖前值。处理：`object_pairs_hook` 检测重复键并抛错 → 400 INVALID_JSON；`parse_constant` 拒绝 NaN/Infinity；非 UTF-8 正文也是 400。自测第 59 项通过。
4. **鉴权顺序 401 → 403 → 422**：最初把正文校验放在权限之前，普通用户提交坏正文会先得到 422。改为先认证、再检查角色、最后才解析/校验正文；401 统一带 `WWW-Authenticate: Bearer`（登录失败是 `CourseLogin realm="common-v1"`）。自测第 42–44 项通过。
5. **并发原子性**：所有写操作放在全局锁 + `BEGIN IMMEDIATE` 事务里；`counters` 表分配序号不复用。并发脚本四项均通过。
6. **令牌撤销**：access 有实际变化（角色或状态）时删除目标账号全部令牌；同值提交不撤销；停用账号后登录返回 401 INVALID_CREDENTIALS。自测第 46–55 项与评测器 P2 通过。

## 六、版本信息

- 仓库：https://github.com/marcus-37/lab1-takeout
- 实验五目录：`lab5/`（`code/` 为提交的构建上下文，`tests/` 为自测脚本，`_selftest/` 为自测原始输出与截图）
- 提交包：`实验5_241880548_王睿阳.zip`（`report.pdf` + `code/`）




