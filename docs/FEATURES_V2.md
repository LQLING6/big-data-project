# 进阶功能实现说明：多截止项、竞赛日历、资格硬约束与邮件 Outbox

本文记录在 Flask 版 CampusComp AI 上新增的四项能力及其设计边界：

1. 多截止项与改期检测
2. 竞赛日历与 ICS 导出
3. 参赛资格抽取与硬约束
4. 邮件 Outbox 与投递

实现原则是**增量演进**：保留原有 `competition.registration_deadline/event_start/event_end` 作为抓取与兼容字段，新表和新字段由启动迁移自动补齐，不要求删库。“人工审核发布/版本证据”与生产级任务队列不在本次范围；因此当前资格与改期仍然基于公开原文的自动抽取，不能替代官方审核。

---

## 1. 多截止项与改期检测

### 数据表

`competition_deadline`：

| 字段 | 说明 |
|---|---|
| `competition_id` | 所属赛事 |
| `kind` | `registration` / `school` / `submission` / `preliminary` / `semifinal` / `final` / `event_start` / `event_end` / `event` |
| `label` | 页面显示名称 |
| `start_at` / `due_at` | 开始与截止/到期时间 |
| `precision` | `exact` / `day` / `month` / `unknown` |
| `is_primary` | 是否主要报名截止时间 |
| `evidence_text` / `source_url` | 原文片段与来源线索，主要供后台/追溯使用 |

`deadline_change`：记录同一截止项变更前后的时间，供详情页“时间变更记录”和订阅者通知使用。

### 提取与同步

- `build_deadline_candidates()` 从 `registration_start/deadline`、`event_start/end` 及详情正文生成截止项。
- 正文只识别明确标签：`校赛/校内截止`、`作品/材料提交截止`、`初赛`、`复赛`、`决赛`、`比赛时间`。抽不到的行不生成，避免伪造日期。
- 支持 `2027年1月5日-1月8日` 的同月简写范围。
- 爬虫新增或更新赛事后调用 `sync_competition_deadlines()`；已有截止时间发生变化时写入 `deadline_change`。
- 赛事详情页读取时也会把当前字段同步到截止项表，避免旧数据或手工修改后不一致。

### 改期通知与提醒

- 订阅者收到 `deadline_change` 类型站内通知，同时进入邮件 Outbox。
- `sync_deadline_reminders()` 对报名、校赛、作品提交、初赛/复赛/决赛在 7 天内到期的截止项生成提醒；比赛开始/结束只进入日历，不触发倒计时提醒。
- 通知去重键包含截止项 id 和到期时间；改期后新时间会生成新提醒。

---

## 2. 竞赛日历

### 页面与接口

- `GET /calendar?month=YYYY-MM&scope=all|subscribed`：月历 + 当前月时间线。
- `GET /calendar.ics?scope=all|subscribed`：导出 ICS（按日期全天事件）。
- 登录后可切换“我的订阅”；未登录访问 `scope=subscribed` 会跳转登录。
- 日期统一按 `Asia/Shanghai` 展示；没有结构化日期的赛事不会被强行放入某一天。

### 交互

- 月历格子和下方时间线都链接到赛事详情页的 `#deadlines` 锚点。
- 通过不同颜色区分报名/校内/提交/初赛决赛/比赛时间。
- 关闭或已结束的时间点仍然显示，但状态为“已截止/已结束”。
- 日历页面只读取已入库的 `competition_deadline`，不额外发网络请求。

---

## 3. 参赛资格硬约束

### 画像字段

`user` 表新增：

- `school`：学校
- `degree_level`：专科 / 本科 / 硕士 / 博士
- `graduation_year`：毕业年份
- `email` / `email_enabled`：邮件提醒联系方式与开关

旧库启动时用已有年级做保守推断：大一至大四 → 本科，研究生 → 硕士；其余留空。学校、邮箱需用户在画像页补全。

### 赛事资格

`competition.eligibility_json` 保存从标题/摘要/正文抽取的结构化条件，可包含：

```json
{
  "degree_levels": ["本科", "硕士"],
  "grades": ["大二", "大三", "大四"],
  "majors_include": ["计算机", "软件工程"],
  "majors_exclude": [],
  "team_min": 3,
  "team_max": 5,
  "evidence": "参赛对象：……"
}
```

抽取规则：

- 只识别“参赛对象/大赛对象/参赛资格/报名条件/面向/仅限”等明确语境；
- “硕士研究生/博士研究生”只对应单一学历，裸写“研究生”按硕士+博士处理；
- 支持“本、专科”“本科及以上”“大二及以上”“每队不超过 5 人”“≤5 人”“上限 8 人”等写法；
- “不限专业”只把专业标为不限；对“仅限/限报/只限……专业”才抽取专业限制；“鼓励/支持跨专业”不会当成硬限制；
- 超长段落（> 800 字）不参与抽取，降低协办单位名单等噪声的误判；
- 每项保留原文依据，便于详情页查看。

### 三态判定

`evaluate_eligibility()` 返回：

| 状态 | 含义 |
|---|---|
| `eligible` | 已知条件都符合 |
| `ineligible` | 至少一项明确不符合 |
| `unknown` | 条件未公布、画像缺字段或无法判断 |

约束：

- 只有 `ineligible` 会从 AI 候选池中排除；
- `unknown` 保留推荐和详情，但提示“资格待确认”；
- AI 输出不能覆盖资格判断；
- 详情页展示资格状态、条件摘要、判断理由与“资格依据原文”。

### 与 AI 推荐的衔接

- `profile_payload()` 增加 `degree_level`、`graduation_year`，但不发送邮箱、账号、密码；
- `recommendation_pool()` 先做资格评估，再进入过期/演示/数量限制逻辑；
- 推荐页显示每项资格徽标和“已排除明确不符合赛事”的说明；
- 资格变化会改变赛事目录 payload，进而使推荐缓存失效。

---

## 4. 邮件 Outbox

### 表结构

`outbox` 保存邮件任务：

| 字段 | 说明 |
|---|---|
| `user_id` / `notification_id` | 收件人与对应站内通知 |
| `to_email` / `subject` / `body` / `link` | 邮件内容与完整链接素材 |
| `dedupe_key` | 唯一键，避免同一通知重复入队 |
| `status` | `pending` / `sending` / `sent` / `failed` |
| `attempts` / `max_attempts` | 尝试次数 |
| `next_attempt_at` | 下次重试时间（退避） |
| `last_error` / `provider` / `provider_message_id` | 失败原因与投递凭据 |

### 入队

- `create_notification()` 在写入站内通知成功后，如果用户有邮箱且 `email_enabled=1`，同事务写入 outbox；
- 站内通知因 `dedupe_key` 被忽略时，邮件也不会重复入队；
- 订阅按钮/登录触发的截止提醒、新赛事摘要、改期提醒同样走该链路。

### 投递

两种触发方式：

1. **管理员后台**：“处理待发邮件”按钮，POST `/admin/outbox/process`；
2. **命令行 worker**：

```bash
python process_outbox.py
python process_outbox.py --limit 20
```

Provider 由 `EMAIL_PROVIDER` 控制：

- `console`（默认）：只打印到终端，适合本地演示；
- `smtp`：使用 `SMTP_HOST/SMTP_PORT/SMTP_USERNAME/SMTP_PASSWORD` 等配置真实发送；
- `disabled`：不投递，后台显示“未启用”。

失败处理：

- 单次失败后状态回到 `pending`，记录 `last_error`，按 `EMAIL_RETRY_DELAY_SECONDS` 退避；
- 达到最大次数后标记 `failed`，可在后台看到失败原因；
- 成功时记录 `sent_at`、provider 和 message id；
- 当前 `pending` 包含待发送和待重试任务。

### 安全与边界

- 邮箱只用于通知，不进入 AI Prompt；
- 默认 `console` 不真实发信，不会向外部域名发送演示邮件；
- 未实现邮箱验证码、退信处理、打开率统计；SMTP 配置需自行测试；
- 没有独立常驻 worker，生产环境建议用 cron/Task Scheduler 定时运行 `process_outbox.py`，或迁移到 RQ/Celery。

---

## 配置项

新增环境变量见 `.env.example`：

| 变量 | 默认值 | 说明 |
|---|---|---|
| `APP_BASE_URL` | `http://127.0.0.1:5000` | 邮件中链接的站点根地址 |
| `EMAIL_PROVIDER` | `console` | `console` / `smtp` / `disabled` |
| `EMAIL_FROM` | `noreply@campuscomp.local` | 发件人 |
| `EMAIL_MAX_ATTEMPTS` | `3` | 最大尝试次数 |
| `EMAIL_RETRY_DELAY_SECONDS` | `300` | 重试退避 |
| `EMAIL_BATCH_SIZE` | `50` | 单次处理上限 |
| `SMTP_HOST` / `SMTP_PORT` | 空 / `587` | SMTP 配置 |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | 空 | SMTP 登录 |
| `SMTP_USE_TLS` / `SMTP_USE_SSL` | `true` / `false` | 加密方式 |

---

## 兼容升级与测试

- 启动时 `init_db()` 创建新表、补齐新列；`sync_all_deadlines()` 回填多截止项；`backfill_eligibility()` 回填资格条件。
- 现有 DB 无需重建；默认账号会得到示例学校/学历/邮箱的种子数据（新库）；旧库可在画像页补全。
- 新增测试：
  - `tests/test_feature_deadlines_calendar.py`
  - `tests/test_feature_eligibility.py`
  - `tests/test_feature_outbox.py`
- 运行：

```bash
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = "1"
python -m pytest -q
```

---

## 已知边界

- 多截止项与资格条件都依赖原文抽取，无法覆盖所有自然语言写法；无法确认时保留 `unknown` 或仅保留主要截止时间。
- 当前没有“人工审核发布/版本证据”工作流；资格硬约束适合作为推荐过滤与风险提示，不应替代官方报名资格审核。
- 邮件 Outbox 是应用级队列，默认 `console`；生产级重试、并发 worker、监控和退信处理需要独立部署。
- 单进程 Flask + SQLite 的架构边界仍然存在；本次没有引入 Redis/Celery/PostgreSQL。
