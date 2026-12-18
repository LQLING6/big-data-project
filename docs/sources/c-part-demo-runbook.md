# C 部分运行手册与演示步骤

本手册用于本地验证 C 部分的来源台账、离线样本、受控来源运行、待审发布、审核后台和字段提取试评。普通流程不访问外部网站，不启用真实网络采集。

## 1. 环境准备

在项目根目录准备 Python 虚拟环境并安装依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
```

以下命令在 `backend/` 目录执行。如需避免改动日常演示数据库，可使用独立的演示数据库：

```powershell
cd backend
$env:PYTHONUTF8 = "1"
$env:DATABASE_URL = "sqlite:///./campuscomp-c-demo.db"
..\.venv\Scripts\python.exe -m app.cli init-demo
```

如使用已有的项目环境，将 `..\.venv\Scripts\python.exe` 替换为对应的 Python 解释器路径。

## 2. 来源台账与离线样本检查

### 2.1 来源就绪度报告

```powershell
python -m app.cli source-readiness
```

预期结果：

```text
status: blocked_no_allowed_source
pending: 6
allowed: 0
rejected: 2
offline sample_count: 12
network_used: false
```

该命令不访问网络，只读取 `docs/sources/registry.csv` 和 12 份离线样本。

### 2.2 人工预审真实格式样例

```powershell
python -m app.cli review-notice ../docs/sources/examples/src-004-2026-international.json
```

预期输出中 `review_status` 仍为 `pending`，不会写入数据库，也不会进入公开列表。

## 3. 写入一条待审演示通知

使用明确标注的本地审核演示通知，不进行网络采集：

```powershell
python -m app.cli stage-review ../docs/sources/examples/demo-pending-review.json
```

预期输出包含：

```text
review_id
status: pending
competition_review_status: pending
network_requests: 0
```

该命令会在演示数据库中创建：

- 一个 `network_enabled=false`、`policy_status=pending` 的本地来源；
- 一个 `review_status=pending` 的赛事；
- 一条待审记录，包含三个时间节点、资格范围和原文证据。

## 4. 管理员审核后台演示

### 4.1 启动后端

在一个终端中，保持上面的 `DATABASE_URL`：

```powershell
cd backend
$env:PYTHONUTF8 = "1"
$env:DATABASE_URL = "sqlite:///./campuscomp-c-demo.db"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### 4.2 启动前端开发服务器

在另一个终端中，需要 Node.js 和 pnpm：

```powershell
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

打开 `http://127.0.0.1:5173`，点击管理员演示账号快捷入口，然后进入左侧“通知审核”。

### 4.3 演示操作顺序

1. 在“待审”列表点击“校园数据分析挑战赛（本地审核演示）”；
2. 查看待审摘要、当前公开状态和字段证据对照：
   - 学校范围：示例大学；
   - 培养层次：本科；
   - 年级：1–4；
   - 校内选拔：2027-03-20，日期精度；
   - 主办方报名：2027-04-15 18:00，精确时间；
   - 比赛日程：2027-05-20，日期精度；
   - 报名入口和字段原文证据。
3. 填写审核原因，验证以下操作：
   - 点击“批准并发布”：赛事进入公开列表，版本和证据同步更新；
   - 点击“驳回”：公开列表保持原状态，审核记录显示驳回原因；
   - 点击“修正后复核”：修改通知 JSON 后提交，生成新的待审记录，旧记录标记为已替代，新记录仍需再次批准。
4. 批准后切回学生视图或进入“赛事广场”，确认新赛事可见；打开详情弹窗，检查“来源证据”面板中的字段证据、三个时间节点证据、缺失状态和原文链接。如果之前已有精确订阅，旧提醒计划应被取消并按新版本重排。

学生账号访问 `/api/v1/admin/reviews` 会返回 `403`，未登录访问会返回 `401`。

## 5. 字段提取试评

C5 当前只有 12 份合成回归样本，不能替代 100 条真实通知的正式评估：

```powershell
python -m app.cli evaluate-extraction `
  --dataset app/fixtures/extraction_trial.json `
  --output ../docs/sources/evidence/2026-12-18-extraction-trial.json
```

当前报告应显示：

```text
mode: trial
status: trial
formal_threshold_met: false
sample_count: 12
missing_formal_sample_count: 88
```

正式报告必须满足 100 条可留存真实通知、双人标注、裁决和复核记录，且准确率达到 95%、召回率达到 90%。

## 6. 自动化验证

一键离线验证整条 C 部分流程：

```powershell
python ..\scripts\verify_c_part.py
```

脚本使用临时 SQLite 数据库，串联来源台账、待审演示通知、管理员批准发布、公开接口和 C5 试评，预期输出 `passed: true`、`network_requests: 0`，退出后自动清理临时数据库。

本次实际验证结果见 [C 部分本地验证记录](evidence/2026-12-18-c-part-validation.md)。

后端测试：

```powershell
python -m pytest -q
```

前端类型检查与生产构建：

```powershell
cd frontend
pnpm run build
```

建议截图存档：

1. `source-readiness` 输出；
2. 审核详情中的字段证据对照；
3. 批准发布后公开赛事详情及版本号；
4. 修正生成的替代审核记录；
5. 后端测试通过结果；
6. 前端构建通过结果。

## 7. 演示后的清理

如使用独立数据库，演示结束后删除 `backend/campuscomp-c-demo.db` 即可。不要修改 `docs/sources/registry.csv` 的 `policy_status` 来绕过真实来源审批，也不要在演示中开启真实网络采集。
