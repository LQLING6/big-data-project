# C04 真实通知待审、发布与延期更新

本模块对应 C4，用离线真实格式通知验证“待审—核验—发布/驳回—修正复核”流程，不访问外部网站。

实现位置：

```text
backend/app/routers/reviews.py
backend/app/services/review_records.py
backend/app/services/review_workflow.py
backend/app/services/normalized_ingestion.py
backend/tests/test_review_workflow.py
```

## 1. 权限与边界

所有审核接口位于 `/api/v1/admin/reviews`，统一要求管理员身份：

- 未登录请求返回 `401`；
- 学生账号调用返回 `403`；
- 公开列表 `/api/v1/competitions` 和公开详情 `/api/v1/competitions/{id}` 只返回 `review_status=approved` 的赛事；
- 待审、驳回和已发布赛事的待审更新都不会通过公开接口返回。

## 2. 审核接口

| 方法 | 路径 | 作用 |
|---|---|---|
| `GET` | `/api/v1/admin/reviews?status=pending` | 查看待审列表；`status` 可取 `pending`、`approved`、`rejected`、`superseded`、`all` |
| `GET` | `/api/v1/admin/reviews/{review_id}` | 查看待审通知、已发布快照、字段证据对照和修正记录 |
| `POST` | `/api/v1/admin/reviews/{review_id}/approve` | 批准并发布，请求体包含 `reason` |
| `POST` | `/api/v1/admin/reviews/{review_id}/reject` | 驳回，请求体包含 `reason` |
| `POST` | `/api/v1/admin/reviews/{review_id}/correct` | 提交修正后的 `NormalizedNotice`，生成新的待审记录并替代旧记录 |

详情中的 `field_comparison` 同时给出：

- 字段当前值、待审值和是否变化；
- 当前证据与待审证据；
- 每个截止类型的精度、时间值、原文引用和来源地址。

## 3. 管理员页面

前端新增 `frontend/src/views/ReviewView.vue`，管理员登录后通过左侧“通知审核”进入：

- 按待审、已发布、已驳回、已替代和全部状态筛选；
- 查看待审摘要、当前公开版本和字段证据对照；
- 填写原因后批准发布或驳回；
- 在修正编辑器中修改通知 JSON，提交后生成新的待审记录并替代旧记录；
- 批准发布后自动刷新公开赛事、个人订阅和后台状态。

前端本地构建验证：

```powershell
pnpm run build
```

## 4. 状态与版本

审核状态：

```text
pending -> approved
pending -> rejected
pending/rejected -> corrected -> 新的 pending
```

规则：

- 新真实赛事以 `pending` 隐藏入库，管理员批准后才公开；
- 已发布赛事收到延期或修正内容时，C2 只新增 `NoticeVersion` 和待审记录，不替换公开字段；
- 批准待审更新时，已发布赛事版本递增，新截止写入 `Competition` 和 `CalendarEntry`，并调用 `replan_competition` 取消旧提醒计划、建立新计划；
- 驳回不修改公开赛事；
- 修正会创建新的 `NoticeVersion` 和待审记录，旧记录标记为 `superseded`，修正后的版本仍需重新批准。

每次批准、驳回和修正都会写入审计记录，包含：

- 操作者 `actor_id`；
- 操作时间 `created_at`；
- 操作原因 `reason`；
- 待审记录编号、通知版本编号；
- 发布后的赛事版本编号；
- 内容指纹。

## 5. 当前存储说明

为避免在 C4 阶段修改 B 负责的共享模型和迁移，待审快照、审核结论和修正关系暂存在现有 `audit_logs` 表中，通过固定 `action` 前缀区分：

```text
notice_review_submitted
notice_review_approved
notice_review_rejected
notice_review_corrected
```

后续若 B 确认新增独立审核表，可保持现有接口不变，仅替换 `review_records.py` 的存储实现。

## 6. 离线验证

在 `backend/` 目录运行：

```powershell
python -m pytest -q tests/test_review_workflow.py
```

测试使用 `httpx.MockTransport` 和本地样本，覆盖：

- 学生和匿名用户无法访问审核接口；
- 待审通知不进入公开列表和详情；
- 审核详情包含字段证据对照；
- 管理员批准后公开可查并记录操作者、时间和原因；
- 延期待审不替换已发布截止，批准后版本递增并重排提醒；
- 驳回保留已发布数据；
- 修正生成新待审记录并替代旧记录。
