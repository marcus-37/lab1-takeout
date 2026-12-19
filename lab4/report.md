# 实验四 软件分析、测试与修复

项目名称：外卖点餐与配送系统（校园食光）
学号：241880548　姓名：王睿阳　日期：2026-12-19

## 一、实验概述

本实验的对象是实验三实现的「校园食光」外卖点餐与配送系统（`campus_eats`，Python 3.10 + PySide6 + SQLite），代码位于仓库 `lab4/project/`，共 44 个源文件、约 5800 行。项目已有 63 个 pytest 用例与一份 `.pylintrc`。

实验完成四件事：用静态分析、大语言模型、第二种静态分析工具（替代形式化工具）对项目做缺陷检测并评估真假阳性；用单元测试、集成测试、模糊测试验证代码；修复 6 个缺陷并用回归测试证明修复有效；配置 GitHub Actions 持续集成。

## 二、软件分析

### 1 静态分析工具：Pylint

- **选择理由**：项目是 Python，Pylint 是最常用的静态检查器，能覆盖错误、警告、重构、约定四类规则。
- **运行方式**：项目自带 `.pylintrc` 屏蔽了大量设计类检查（只看到 1 条 C0415）。为了让缺陷有足够样本，采用 Pylint 默认规则（`--disable=all --enable=E,W,R,C`）扫描整个 `campus_eats` 包，JSON 输出：

```
python -m pylint campus_eats --disable=all --enable=E,W,R,C --output-format=json --output=pylint.json
```

- **运行结果**：41 条报告，全部是 refactor/convention 类（R0902 属性过多、R0913 参数过多、R0801 重复代码、C0415 函数内导入、C1805 空值比较风格等），没有 error 级问题。
- **抽样评估（最多 5 条，混合不同类型）**：

| # | 编号 | 位置 | 报告内容 | 判定 | 理由 |
| --- | --- | --- | --- | --- | --- |
| 1 | C0415 | `ui/theme.py:79` | 函数内 `import` | 真阳性 | 函数体内导入会掩盖依赖关系，确实存在 |
| 2 | R0801 | `ui/__init__.py:1` | customer_view 与 merchant_view 顶栏重复 | 真阳性 | 两处登出按钮与处理逻辑重复，改一处易漏另一处 |
| 3 | C1805 | `services/order_service.py:140` | `available == 0` 可改 `not available` | 误报 | 写法语义正确，只是风格建议 |
| 4 | R0902 | `models/cart_order.py:104` | Order 类 22 个属性 | 误报 | 领域实体字段由业务决定，项目配置也已屏蔽 |
| 5 | R0913 | `services/audit_service.py:19` | `record()` 8 个参数 | 误报 | 审计落库字段多属设计需要，项目配置已屏蔽 |

结论：Pylint 对**代码质量**（重复、导入位置）有检出能力，对**功能缺陷与安全问题**几乎没有检出——5 条抽样里 2 条真阳性都是可维护性而不是正确性问题。

### 2 静态分析工具：Bandit（替代形式化工具）

形式化工具（ESBMC/JBMC）主要面向可编译、无复杂 GUI 的 C/C++/Java 程序，而本项目是 Python + PySide6 桌面程序，依赖 SQLite 与动态类型，无法转换成合适的验证目标；题目允许「无法使用形式化工具的，另选一个静态分析工具」，因此改用面向安全问题的 Bandit。

- **运行方式**：

```
python -m bandit -r campus_eats -q -f json -o bandit.json
```

- **运行结果**：12 条——B101 `assert` 8 条、B608 SQL 字符串拼接 1 条、B105 硬编码口令 1 条、B110 try/except/pass 1 条。
- **抽样评估**：

| # | 编号 | 位置 | 报告内容 | 判定 | 理由 |
| --- | --- | --- | --- | --- | --- |
| 1 | B110 | `ui/main_window.py:88` | try/except/pass 吞异常 | 真阳性 | `scheduler.run_due()` 的异常被静默丢弃，自动任务失败无日志无提示 |
| 2 | B608 | `repositories/catalog.py:121` | f-string 拼 SQL | 误报 | f-string 只插入占位符 `marks`（`?,?,?`），keyword 走参数化传入 |
| 3 | B105 | `seed.py:17` | 硬编码密码 `123456` | 误报 | 演示数据初始口令，README 已写明，非生产凭据 |
| 4 | B101 | `repositories/accounts.py:46` | 使用 assert | 误报 | 内部不变量断言，非用户输入校验，原型未以 `-O` 运行 |
| 5 | B101 | `repositories/orders.py:39` | 使用 assert | 误报 | 同上 |

结论：Bandit 能命中真阳性但**误报率高**（4/5），B101 与 B105 对教学项目基本是噪声；B608 那一条还演示了静态规则「只认字符串拼接形式、不理解参数化占位符」的局限。

### 3 大语言模型分析

- **工具与模型**：OpenCode CLI 内置 Agent，模型 DeepSeek V4.1 Flash。
- **Prompt 设计**（要点）：给定项目目录与实验一需求编号约束（REQ-005/010/011/014/016/022/026 等）；要求逐个审查 `services/`、`models/`、`repositories/` 的关键路径；每条输出必须包含：文件、行号、CWE 类别、代码片段、**可复现的触发步骤**、修复建议；明确「只报能走通代码路径的真实缺陷，不报风格问题、不报功能缺失」；要求对照 `tests/` 排除已有测试约定的行为。
- **分析范围**：8 个 service 文件 + 核心模型与仓储，约 2500 行。
- **结果**：8 个候选缺陷，人工用脚本逐一复现后确认 6 个为真实缺陷（全部已修，见第四部分），另有 1 个误报。抽样评估：

| # | CWE | 名称 | 位置 | 判定 | 说明 |
| --- | --- | --- | --- | --- | --- |
| 1 | CWE-682 | 强制退款超额 | `services/aftersale_service.py:113` | 真阳性 | 部分退款后强制退款按实付全额，累计超限抛错 |
| 2 | CWE-682 | 配送异常取消超额 | `services/dispatch_service.py:122` | 真阳性 | 同上，取消订单卡在配送异常 |
| 3 | CWE-682 | 跨日库存行 | `services/payment_service.py:193` | 真阳性 | 跨午夜支付/取消操作了次日库存行，预占泄漏 |
| 4 | CWE-703 | 先退款后判状态 | `services/aftersale_service.py:89` | 真阳性 | 出餐后同意取消：钱已退、取消失败 |
| 5 | CWE-20 | 拒单未校验状态 | `services/order_service.py:252` | 真阳性 | 未支付订单被拒单后预占库存不释放 |
| 6 | CWE-20 | 全角数字绕过金额正则 | `models/money.py:12` | 误报 | `\d` 匹配全角数字，但 `int()` 同样接受，结果正确 |

### 4 形式化验证工具（说明）

未采用形式化工具。原因：项目为 Python + PySide6 桌面应用，含 SQLite、GUI 事件循环、动态类型与大量 IO 异常路径，ESBMC 的 Python 前端只能处理有限子集，无法对真实业务路径做有意义的验证；本机为 Windows 也没有现成发行版。按实验要求「因项目语言、特性无法使用形式化工具时另选一个静态分析工具」，第二个工具选择 Bandit（见第 2 小节）。

### 5 植入缺陷实验

为检验工具的检出能力，把项目复制到 `planted_exp` 副本，主动植入 4 种不同类型的缺陷（真实项目已回退，不受影响）：

| 缺陷 | 类型 / CWE | 植入位置 | 植入方式 | Pylint | Bandit | 大模型 |
| --- | --- | --- | --- | --- | --- | --- |
| P1 | 资源泄漏 CWE-772 | `services/payment_service.py:196` 新增 `export_daily_report` | `fh = open(path,"w")` 不关闭、不指定编码 | **检出**（W1514 + R1732） | 未检出 | **检出** |
| P2 | 除零 CWE-369 | `services/payment_service.py:202` 新增 `average_order_value` | 当日无订单时除以 0 | 未检出 | 未检出 | **检出** |
| P3 | SQL 注入 CWE-89 | `repositories/catalog.py:122` | 把 `LIKE ?` 改成 f-string 拼 keyword | 未检出 | **检出**（B608） | **检出** |
| P4 | 空指针 CWE-476 | `services/dispatch_service.py:263` | `_require_rider` 去掉 `rider is None` 判空 | 未检出 | 未检出 | **检出** |

植入缺陷的检出详情记录在 `analyze/planted_experiment.json`；原始项目的 5 条抽样记录在 `analyze/<工具>/true_positive.json` 与 `false_positive.json`。

结论：**规则明确的模式**（未关闭文件、字符串拼 SQL）静态工具能命中；**依赖数据流与业务语义的缺陷**（除零前提、空指针路径）只有大模型能指出，而且大模型还需要人工用脚本复现才能确认。

### 6 误报率与工具能力对比

| 工具 | 抽样数 | 真阳性 | 误报 | 误报率 | 主要误报原因 |
| --- | --- | --- | --- | --- | --- |
| Pylint | 5 | 2 | 3 | 60% | 把设计取舍（实体字段多、参数多）当问题；风格建议被计为告警 |
| Bandit | 5 | 1 | 4 | 80% | 不理解参数化占位符；B101/B105 对教学项目是噪声 |
| 大模型 | 6 | 5 | 1 | 17% | 对 Python 运行细节（Unicode 数字）想当然，没有实际验证 |

能力对比：Pylint 擅长规范与可维护性、零配置；Bandit 擅长安全反模式（但误报高）；大模型擅长跨文件的业务逻辑与状态机边界，但对语言细节会编造，必须逐条复现。**推荐组合**：CI 里常驻 Pylint（用项目自己的 `.pylintrc` 做质量门禁）+ Bandit（只看 MEDIUM 及以上、并加 `# nosec` 注解白名单）做安全扫描；业务逻辑缺陷交给大模型审计 + 人工编写回归测试，三者互补。

## 三、软件测试

### 1 单元测试与覆盖率

- **环境**：Windows 11，Python 3.10.11，pytest 9.2.0，pytest-cov 7.1.0，coverage 7.16.2；测试使用内存 SQLite 与 FakeClock（不依赖真实时间）。
- **对象**：全部业务模块；选定的「子功能」为**订单与支付**（`order_service`、`payment_service`、`cart_order`、`money` 四个模块）。
- **方法**：等价类划分 + 边界值（金额 0.01/0.00/超两位小数、库存恰好为 0、超时边界 30 分钟/10 分钟）+ 错误猜测（越权、重复支付、并发）。
- **结果**：全部 **74 个用例通过**（原 63 + 回归 8 + 集成 3）；选定子功能覆盖率 **86%**（`order_service` 82%、`payment_service` 88%、`cart_order` 100%、`money` 90%），满足「≥80% 或 ≥10 条」；全项目 57%（GUI 层未覆盖）。原始输出见 `test/unit/coverage_*.txt`。

### 2 集成测试

- **对象**：覆盖 6 个模块——订单服务、支付与退款服务、配送调度服务、售后与仲裁服务、审计服务、商品与库存服务。
- **方法**：自底向上，在内存数据库上装配整个 App，按真实业务流程串联服务调用。
- **用例与结果**（`project/tests/test_lab4_integration.py`，3 个用例全通过）：

| 用例 | 预期 | 实际 |
| --- | --- | --- |
| 正常链路：浏览 → 预占 → 支付 → 接单出餐 → 派单送达 → 确认收货 | 库存减少、状态逐级流转、审计有 4 类记录 | 通过 |
| 异常链路：支付 → 部分退款 → 出餐 → 配送异常 → 管理员取消 | 退剩余额度，`refunded_fen == pay_amount_fen` | 通过 |
| 出餐后取消申请 | 商家/管理员同意都抛 `ValidationError`，退款 0 | 通过 |

### 3 模糊测试

- **工具**：Hypothesis 6.168.5（Python 属性测试 / 模糊测试库）。**未用 afl++ 的原因**：afl++ 需要能插桩运行的编译型目标，本项目是 Python + PySide6 桌面程序，无法被插桩；题目允许换工具/换项目，选择 Python 生态可用的 Hypothesis。
- **目标**：`money.yuan_to_fen`（任意文本输入，只允许返回正整数或 `DomainError`）、`catalog.search`（任意关键字）、`orders.preview_submit`（任意楼栋文本）。
- **结果**：真实项目上 1400+ 次随机输入**未发现崩溃**（非法输入都抛 `DomainError`）；在植入缺陷副本上发现 4 类崩溃，可作为「能产生崩溃的测试用例」复现：

| 用例 | 输入 | 异常 | 位置 | 原因 |
| --- | --- | --- | --- | --- |
| F1 | 当日无订单的商家调用 `average_order_value` | `ZeroDivisionError` | `planted_exp/services/payment_service.py:202` | 除数为 0（植入 P2） |
| F2 | 不存在的骑手 id 调用 `_require_rider` | `AttributeError: 'NoneType' object has no attribute 'online'` | `dispatch_service.py:263` | 空指针解引用（植入 P4） |
| F3 | `catalog.search("a\x00b")` | `ValueError: the query contains a null character` | `planted_exp/repositories/catalog.py:122` | SQL 字符串拼接（植入 P3） |
| F4 | `catalog.search("%' UNION SELECT 1 --")` | `sqlite3.OperationalError` | 同上 | SQL 注入破坏查询（植入 P3） |

复现命令：`python test/fuzz/fuzz_probe.py --planted`（完整日志见 `test/fuzz/fuzz_planted_log.txt`）。另外 `repro_fuzz.py` 可单独复现 F3、F4。修复后的真实项目上同类输入只会得到 `ValidationError`。

### 4 持续集成（CI）

- 工作流文件：仓库根目录 `.github/workflows/ci.yml`（副本见 `test/ci/ci.yml`）。
- 触发：push 到 main 或向 main 提 PR。
- 步骤：检出 → Python 3.10 → 安装 Qt 无头依赖库 → 安装依赖 → 以 `QT_QPA_PLATFORM=offscreen` 跑全量 pytest。
- 运行结果：工作流 `Campus Eats CI` 由本次 push 触发，运行状态 Success；作业 `build-and-test` 的 9 个步骤全部绿色对勾。截图如下（原图见 `test/ci/`）。

![图 1 Actions 运行概览：工作流 Campus Eats CI，Triggered via push，Success](build/img/actions_success.png){w=86%}

![图 2 作业 build-and-test 的步骤全部成功](build/img/actions_steps.png){w=86%}

```yaml
name: Campus Eats CI
on:
  push:
    branches: [ main ]          # 推送到 main 时触发
  pull_request:
    branches: [ main ]          # 向 main 提 PR 时触发
jobs:
  build-and-test:
    runs-on: ubuntu-latest
    defaults:
      run:
        working-directory: lab4/project
    steps:
      - uses: actions/checkout@v4                      # 检出代码
      - uses: actions/setup-python@v5                  # Python 3.10 + pip 缓存
        with:
          python-version: '3.10'
          cache: pip
          cache-dependency-path: lab4/project/requirements.txt
      - name: Install system libraries for Qt          # Qt 无头运行所需
        run: |
          sudo apt-get update
          sudo apt-get install -y libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1
      - name: Install dependencies                     # 项目依赖 + 测试工具
        run: |
          python -m pip install --upgrade pip
          pip install -r requirements.txt
          pip install pytest pytest-cov
      - name: Run unit tests with coverage             # 运行全部单元测试
        env:
          QT_QPA_PLATFORM: offscreen
        run: pytest -q --cov=campus_eats --cov-report=term-missing
```

## 四、软件修复报告

根据大模型分析与回归验证，定位并修复了 6 个缺陷（超过要求的 3 个），每个都补了回归测试（`project/tests/test_lab4_regression.py`，8 个用例）：

| 编号 | 位置 | 缺陷 | 修复方式 |
| --- | --- | --- | --- |
| D1 | `aftersale_service.py:113` | 强制退款按整单实付退款，部分退款后超额 | 改用 `_remaining_refund(order)`，无余额可退时拒绝 |
| D2 | `dispatch_service.py:122` | 配送异常取消同样按整单实付 | `refund_fen = max(pay_amount_fen - refunded_fen, 0)` |
| D3 | `payment_service.py:193`、`order_service.py:487` | 跨午夜后确认/释放操作了次日库存行 | 改用 `order.created_at.date()` 定位下单日的库存行 |
| D4 | `aftersale_service.py:89,127` | 先退款后判状态；出餐后同意取消会「钱退了订单还在」 | 同意前校验订单仍处于制作中，拒绝须填原因 |
| D5 | `order_service.py:252` | 拒单不校验状态，未支付订单拒单后预占泄漏 | 仅允许 `PENDING_ACCEPT` 状态拒单 |
| D6 | `payment_service.py:135`、`repositories/orders.py:240` | 拒绝退款不要求原因；拒绝原因未写库 | 拒绝须填原因；`UPDATE refund` 补上 `reason` 列 |

**验证**：8 个回归用例在修复前的代码上**全部失败**，修复后**全部通过**；原有 63 个用例保持不变、全部通过，加上 3 个集成用例合计 74 个用例。以 D1 为例，修复前后对比如下：

```python
# 修复前（部分退款 500 分后强制退款 → 累计超过实付，抛 ValidationError）
refund_fen = payment.amount_fen if payment else 0
# 修复后（只退剩余可退额度）
refund_fen = self._remaining_refund(order)
if refund_fen <= 0:
    raise ValidationError("订单无剩余可退金额")
```

## 五、大模型使用过程与心得

- **用途**：①代码审计（给目录 + 需求约束，列出候选缺陷与复现路径）；②生成回归测试的初稿；③整理本报告的文字与表格。
- **过程**：先由大模型对 `services/` 等关键模块给出 8 条候选；对每条候选我用 Python 脚本在内存 App 上复现，确认 6 条为真、1 条为误报（Unicode 数字），1 条因需要并发时序仅记录未修；随后修复代码并把复现脚本改写成 pytest 回归用例。
- **心得**：大模型最擅长找「跨函数的状态/金额边界」这类静态工具完全看不见的问题，但必须坚持「每条都要能复现」。它也会把风格问题、推测风险与真缺陷混在一起，还有细节想当然（例如认为 `\d` 只匹配半角数字）。静态工具快而稳但只认模式；三者结合、以测试兜底是目前最可靠的流程。

## 六、版本信息

仓库地址：https://github.com/marcus-37/lab1-takeout
实验四路径：lab4/（project/ 为修复后的项目，analyze/ 为分析记录，test/ 为测试记录）
CI 工作流：.github/workflows/ci.yml








