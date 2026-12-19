# C02 通知输入规范与字段映射

版本：`c02-v1`

检查日期：2026-11-07

## 1. 目标

C02 为 B 的入库与 D 的推荐提供同一套、可校验的通知输入结构。字段缺失时保留未知，不补造默认值。该结构不负责联网，也不直接操作数据库。

实现位置：

```text
backend/app/crawlers/normalized.py
backend/app/fixtures/source_samples.json
```

## 2. Schema 主要字段

| 字段 | 含义 | 缺失策略 |
|---|---|---|
| `schema_version` | 输入结构版本 | 固定为 `c02-v1` |
| `sample_type` | `synthetic` 或 `real` | 必填，不能混用 |
| `source_id` | 来源台账编号 | 必填 |
| `external_key` | 同一来源内的稳定业务键 | 必填 |
| `title` | 通知标题 | 必填 |
| `organizer` | 主办方 | 必填 |
| `category` | 赛事分类 | 必填 |
| `edition` | 届次/年份 | 必填，不能用标题猜 |
| `track` | 赛道 | 必填，不能用标题猜 |
| `school_scope` | 适用学校 | 未公布时为 `null` |
| `allowed_levels` | 培养层次 | 未公布时为空列表 |
| `allowed_majors` | 专业范围 | 未公布时为空列表 |
| `grade_min` / `grade_max` | 年级范围 | 未公布时为 `null` |
| `deadlines` | 多个截止项 | 至少一项；未知项保留 `unknown` |
| `field_states` | 缺失字段状态 | 区分原文明确不限、原文未公布和提取失败；已有值时不填写 |
| `entry_url` | 报名入口 | 未公布时为 `null`，禁止占位链接 |
| `event_date` | 比赛日期 | 未公布时为 `null` |
| `field_evidence` | 字段到原文证据的映射 | 至少一项 |
| `body` | 去噪后的正文/摘要输入 | 必填，不能替代原文证据 |
| `notice_version` | 通知版本 | 从 1 开始，内容变化时递增 |
| `parser_version` | 解析器版本 | 必填，便于回归 |

## 3. 截止项规范

每个截止项包含：

```json
{
  "kind": "organizer_registration",
  "precision": "datetime",
  "at": "2027-03-15T18:00:00+08:00",
  "on_date": null,
  "evidence": {}
}
```

- `kind`：
  - `school_selection`：校内选拔
  - `organizer_registration`：主办方报名
  - `competition_schedule`：比赛日程
- `precision=datetime`：只能提供带时区的 `at`，`on_date` 为空。
- `precision=date`：只能提供 `on_date`，`at` 为空。
- `precision=unknown`：两个值都为空，不能推测为 `23:59`；`unknown_reason` 区分 `not_published`（原文未公布）和 `extraction_failed`（提取失败）。
- 校内截止、主办方截止和比赛日程必须并列保存，不能互相覆盖。

## 4. 与当前数据库模型的映射

| C02 字段 | 当前 `Competition` 字段 | 处理 |
|---|---|---|
| `title` | `title` | 直接映射 |
| `organizer` | `organizer` | 直接映射 |
| `category` | `category` | 直接映射 |
| `summary` | `summary` | 直接映射 |
| `edition` | `edition` | 直接映射 |
| `school_scope` | `allowed_school` | 直接映射 |
| `allowed_levels` | `allowed_levels` | JSON 映射 |
| `allowed_majors` | `allowed_majors` | JSON 映射 |
| `grade_min` / `grade_max` | 同名字段 | 直接映射 |
| `entry_url` | `competition.evidence.entry_url`（暂存） | 独立字段待 B 确认后迁移，当前不丢失入口信息 |
| `deadlines` | `competition.deadline_*` + `calendar_entries` | 主办方报名写入主表；校内选拔和比赛日程分别写入日历节点 |
| `field_evidence` | `competition.evidence` 与 `calendar_entries.evidence` | 保存字段原文、采集时间、来源和解析版本 |
| `notice_version` | `NoticeVersion` 与 `competition.version` | 内容不变不新建版本；内容变化新增通知版本并递增赛事版本 |
| `sample_type` | `is_demo` | `synthetic→true`，`real→false`，真实来源不能冒充演示来源 |

> 当前仍有两个模型约束待 B 确认：同一赛事同一 `kind` 只能有一个日历节点，且 `entry_url` 尚无独立列。C2 在约束未变更前遇到重复 `kind` 会明确报错，不静默丢弃。

## 5. 离线样本

`backend/app/fixtures/source_samples.json` 当前包含 12 份合成样本：

- 正常精确时间
- 仅日期
- 未知截止
- 多截止项
- 专业缺失
- 年级缺失
- 延期后的第二版本
- 跨届
- 跨赛道
- 不同学校范围
- 报名入口缺失
- 仅比赛日程

全部样本均为 `sample_type=synthetic`，当前真实样本数量为 0。普通测试只读取该文件，不访问网络，也不把合成样本计入真实采集量。

## 6. C2 离线入库

入库实现位于 `backend/app/services/normalized_ingestion.py`，只接收已通过 Schema 校验的通知，不访问网络。

- 使用规范化后的语义内容计算内容指纹，忽略采集时间、解析器版本和输入版本号；重复导入同一通知不产生新版本。
- 内容变化时新建 `NoticeVersion` 并递增 `Competition.version`；旧版本记录保留，主办方截止项在证据中记录变更前值，日历节点记录 `previous_deadline_*`。
- 同一通知中的主办方报名截止、校内选拔截止和比赛日程分别写入对应记录，保留日期精度、原文片段和适用对象。
- 同一来源内用 `external_key` 区分赛事；相同 `external_key` 出现不同届次、赛道或学校范围时拒绝合并。
- 已发布真实赛事收到新内容时，只新增待审版本和审计记录，不替换公开截止；核验发布由 C4 接入。
- `unknown` 截止使用 `unknown_reason` 区分未公布与提取失败；缺失的资格字段使用 `field_states` 区分明确不限、未公布与提取失败。

## 7. 审查要求

- B：确认字段可入库、缺失值不会被默认填充、多截止项迁移方案明确。
- D：确认资格、时间精度和证据字段足够使用。
- 审查通过前不得把本 Schema 宣称为真实来源解析结果。
