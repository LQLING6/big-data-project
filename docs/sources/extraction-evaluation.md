# C05 关键字段提取评估

本目录记录 C5 的评估方法、试评结果和正式评估门槛。评估只读取本地样本与人工标注，不访问外部网站。

实现位置：

```text
backend/app/services/extraction_evaluation.py
backend/app/fixtures/extraction_trial.json
backend/tests/test_extraction_evaluation.py
docs/sources/evidence/2026-12-18-extraction-trial.json
```

## 1. 评估口径

评估按三类关键字段统计：

- `eligibility`：学校范围、培养层次、专业范围、年级范围及其缺失状态；
- `deadlines`：校内选拔、主办方报名、比赛日程和比赛日期，包含时间精度、时区归一后的时间、日期或未知原因；
- `entry_url`：报名入口规范化地址或报名入口缺失状态。

事实字符串采用固定前缀：

```text
level:本科
major:计算机科学与技术
grade_min:1
grade_max:4
school_scope_state:not_published
deadline:organizer_registration:datetime:2027-03-15T10:00:00+00:00
deadline:school_selection:date:2027-02-10
deadline:organizer_registration:unknown:not_published
entry_url:https://example.org/apply
entry_url_state:not_published
```

## 2. 指标

每个样本包含解析结果 `predicted` 和用于核对的期望事实。期望事实优先使用复核后的 `adjudicated`；试评没有人工标注时，可使用明确标记为合成参照的 `reference`，但不能据此声称正式指标达标。

按类别和总体分别统计：

- `correct_extracted`：解析结果与期望事实的交集数量；
- `actual_extracted`：实际提取字段数，也是准确率分母；
- `annotated_should_extract`：人工标注应提取字段数，也是召回率分母；
- `accuracy = correct_extracted / actual_extracted`；
- `recall = correct_extracted / annotated_should_extract`；
- `errors`：记录每个样本正例误报 `false_positives` 和漏报 `false_negatives`。

正式门槛保持：

```text
样本数至少 100 条
关键字段准确率至少 95%
关键字段召回率至少 90%
```

## 3. 正式评估与试评

正式评估必须同时满足：

- 至少 100 条可留存真实通知；
- 每条样本有 `annotation_a`、`annotation_b` 和 `adjudicated`；
- 两名标注人员姓名不同；
- 有复核人 `reviewer` 和带时区的复核时间 `reviewed_at`；
- 样本 `sample_type=real` 且 `retention_confirmed=true`。

任一条件不满足时，报告固定标记为：

```text
mode = trial
status = trial
formal_threshold_met = false
```

并列出 `blocking_reasons`、`missing_formal_sample_count`、`samples_missing_annotations`。即使试评指标达到 95% 和 90%，也不会标记为正式通过。

## 4. 可复现信息

每次报告包含：

- `manifest_sha256`：整个数据集（样本、解析版本、预测、标注和复核记录）的规范化指纹；
- `parser_versions`：本次涉及的解析器版本；
- `sample_manifest`：样本清单、范围、解释器版本、标注完整性和指标分母；
- `annotation_records`：两名标注、裁决和复核记录；
- `thresholds`：本次采用的门槛；
- `sample_count`、`required_sample_count`、`missing_formal_sample_count`。

## 5. 当前试评

当前只有 12 份合成回归样本，没有人工双人标注，因此运行结果只能作为试评：

```text
mode: trial
status: trial
sample_count: 12
required_sample_count: 100
missing_formal_sample_count: 88
gold_source: synthetic_reference
formal_threshold_met: false
```

当前 70 项合成参照事实全部匹配，仅说明字段映射和指标计算可运行，不代表真实来源提取准确率。正式评估仍等待组内提供 100 条可留存真实通知和双人标注。

本地运行：

```powershell
python -m app.cli evaluate-extraction `
  --dataset app/fixtures/extraction_trial.json `
  --output ../docs/sources/evidence/2026-12-18-extraction-trial.json
```

测试：

```powershell
python -m pytest -q tests/test_extraction_evaluation.py
```

测试覆盖试评限制、分类指标、正式 100 条样本通过、低于门槛、缺失标注退回试评、报告指纹可复现以及未知截止和缺失入口的提取。
