# C 部分本地验证记录

验证日期：2026-12-18  
验证环境：Windows、Python 3.12.10、Node.js 24.19.0、SQLite 内存数据库与独立临时演示数据库。  
网络约束：所有验证均使用离线样本或 `httpx.MockTransport` 模拟响应，未请求任何真实竞赛网站。

## 1. 自动化测试

后端全量测试：

```text
100 passed, 1 warning
```

唯一警告是 Starlette `TestClient` 对 anyio 旧别名的弃用提示，与业务代码无关。

C 部分专项测试：

| 任务 | 测试文件 | 数量 | 结果 |
|---|---|---:|---|
| C2 通知入库、证据和版本去重 | `backend/tests/test_normalized_ingestion.py` | 8 | 全部通过 |
| C3 受控来源运行与暂停恢复 | `backend/tests/test_source_run_control.py` | 16 | 全部通过 |
| C4 待审、发布、驳回和修正 | `backend/tests/test_review_workflow.py` | 7 | 全部通过 |
| C5 字段提取评估 | `backend/tests/test_extraction_evaluation.py` | 7 | 全部通过 |
| 合计 |  | 38 | 全部通过 |

前端验证：

```text
vue-tsc --noEmit
vite build
32 modules transformed
built successfully
```

公开赛事详情新增结构化证据组件，按字段证据、时间节点、缺失状态和兼容旧证据四类展示原文引用与来源链接；该组件已通过 TypeScript 类型检查和 Vite 构建。

## 2. 来源就绪度

命令：

```powershell
python -m app.cli source-readiness
```

结果：

```text
status: blocked_no_allowed_source
pending: 6
allowed: 0
rejected: 2
offline sample_count: 12
network_used: false
```

当前没有任何获准真实来源，因此真实网络采集保持关闭。

## 3. 本地待审演示

使用独立数据库执行：

```powershell
$env:DATABASE_URL = "sqlite:///./campuscomp-c-demo-check.db"
python -m app.cli init-demo
python -m app.cli stage-review ../docs/sources/examples/demo-pending-review.json
```

结果：

```json
{
  "review_id": 8,
  "status": "pending",
  "competition_id": 7,
  "competition_review_status": "pending",
  "notice_version_id": 7,
  "network_requests": 0
}
```

说明：

- 演示通知包含校内选拔、主办方报名和比赛日程三个时间节点；
- 入库后赛事状态为 `pending`，不会进入公开列表；
- 只写入本地独立数据库，不访问外部网站；
- 临时数据库在验证完成后已删除。

## 4. C5 字段提取试评

命令：

```powershell
python -m app.cli evaluate-extraction `
  --dataset app/fixtures/extraction_trial.json `
  --output ../docs/sources/evidence/2026-12-18-extraction-trial.json
```

结果摘要：

```text
mode: trial
status: trial
formal_threshold_met: false
sample_count: 12
required_sample_count: 100
missing_formal_sample_count: 88
samples_missing_annotations: 12
gold_source: synthetic_reference
overall: 70/70 synthetic reference facts matched
```

说明：该结果仅用于验证指标计算和字段映射流程，不是 100 条真实通知的正式评估；正式评估门槛 95% 准确率和 90% 召回率保持不变。

## 5. 一键离线流程验证

执行：

```powershell
python scripts/verify_c_part.py
```

结果：

```text
passed: true
network_requests: 0
temporary_database: true
```

脚本实际检查了来源无获准状态、三个时间节点入库、待审记录隐藏、学生权限拦截、管理员批准发布、公开版本与证据，以及 C5 试评不得标记为正式通过。

## 6. 截图建议

正式提交报告或演示时建议保存：

1. `source-readiness` 输出；
2. 管理员“通知审核”列表和字段证据对照；
3. 批准发布后的公开赛事详情与版本号；
4. 修正后生成的新待审记录；
5. 后端 100 项测试通过结果；
6. 前端类型检查和生产构建结果。
