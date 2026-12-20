# 赛知 CampusComp AI · 大学生竞赛通知聚合与 AI 推荐

一个可本地一键启动的大学生竞赛通知聚合与 AI 推荐网站，完整展示：

```text
爬虫采集 → 数据清洗入库 → 学生画像 → AI 个性化赛事推荐 → 订阅/通知
```

技术栈：**Python + Flask + SQLite + BeautifulSoup（可选 Playwright）+ OpenAI 兼容接口（默认 DeepSeek）+ Jinja2 + Tailwind CSS**。

> 本项目聚焦公开赛事信息聚合、学生画像与 AI 推荐；采集时请遵守来源站点条款、robots 规则和访问频率要求，报名资格、截止时间以官方通知为准。

## 页面预览

![首页](docs/screenshots/home.png)

## 快速开始

### 方式一：Windows 一键脚本

双击项目根目录下的 `start.bat`。首次运行会自动创建 `.venv` 并安装 `requirements.txt`，随后启动 Flask。

### 方式二：手动命令

```powershell
cd 项目目录
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

macOS / Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

浏览器打开 <http://127.0.0.1:5000>。

- 不需要安装 MySQL、PostgreSQL、Redis；
- 首次启动自动创建 `data/app.db` 并写入默认账号、8 项示例赛事和通知；
- 没有配置 AI 接口时，推荐页会使用**本地规则回退**，仍然可以完成推荐；
- 配置 DeepSeek Key 后重启，推荐模块会自动切换为 OpenAI 兼容的 Chat Completions 调用。

### 默认账号

| 角色 | 用户名 | 密码 | 用途 |
|---|---|---|---|
| 学生 | `student` | `student123` | 计算机背景，验证画像、推荐、订阅、通知 |
| 学生（设计背景） | `designer` | `designer123` | 展示不同画像得到不同推荐 |
| 管理员 | `admin` | `admin123` | 手动启动爬虫、查看日志和原始数据 |

登录页可以直接点击默认账号按钮自动填入。

## 使用流程

### 第一步：管理员观察自动抓取或手动启动

1. 使用 `admin / admin123` 登录，进入“管理后台”；
2. 后台顶部会显示自动抓取计划、最近一次自动抓取、下次自动抓取和当前数据质量；
3. `python app.py` 启动后，内置调度器每天按 `AUTO_CRAWL_TIME`（默认 08:30）自动抓取；如果启动时已错过当天时间且当天还没有自动批次，会延迟补跑一次；
4. 也可以按需要勾选来源：**大学生竞赛信息网**、**全国大学生比赛信息网（172 校园活动网）**、**竞赛通知网（第三方聚合页）**，或本地示例来源，点击“手动启动爬虫”；
5. 右侧终端实时显示来源开始、列表/API 分页、字段补全、重试、新增、更新、重复和错误日志；每个来源失败时会按配置自动重试；
6. 等待页面显示“已完成”；在“爬虫运行记录”中查看触发方式（自动/手动）、新增、更新、重复和错误数量；
7. 在数据质量卡片中查看真实赛事数、缺截止时间/主办方数量，以及直达报名、官方入口、通知原文和无外链的数量；
8. 展开“最近原始抓取数据”中的“查看原始 JSON”，查看清洗前的原始字段。

自动抓取只使用 `sources.json` 中 `enabled=true` 且 `auto_crawl!=false` 的来源；本地示例来源不会自动抓取。**“我爱竞赛网”已实现解析器但默认停用**：该站《用户协议》第八条第 21 款禁止未经许可的爬虫采集，详见下方来源与合规说明。

### 第二步：学生浏览与订阅

1. 使用 `student / student123` 登录；
2. 在“赛事广场”用关键词搜索，例如 `Python`；
3. 点击分类标签筛选，例如“人工智能”“艺术设计”；
4. 打开一项赛事，点击“订阅赛事”；
5. 打开“通知中心”，查看新赛事摘要或截止提醒，点击“标为已读”。

### 第三步：学生画像与 AI 推荐

1. 进入“我的画像”，按“基础信息 / 能力与经历 / 参赛偏好”填写资料：技能标签、证书奖项、竞赛与项目经历、参赛目标、每周投入、组队偏好、期望赛事级别和兴趣赛道；顶部显示资料完整度，保存后生效；
2. 进入“AI 推荐”；
3. 点击“生成我的推荐”；
4. 如果配置了 `AI_API_KEY`，页面会显示模型调用返回的赛事 id、匹配分和理由；
5. 如果没有 Key 或模型调用失败，页面会明确显示本地规则回退结果，不会伪造 AI 结果；
6. 推荐结果写入 `recommendation_cache`。缓存会同时校验画像、可推荐赛事池、AI 配置和 TTL（默认 24 小时），再次打开时有效则直接读取；
7. 画像变化、赛事池变化、切换模型/修正 Key 或缓存过期后，旧缓存自动显示为过期，需要重新生成。

### 第四步：重置数据

停止 Flask 后执行：

```powershell
python reset_demo.py --yes
```

再次运行 `python app.py` 即重新建库和写入初始示例数据。

## AI 配置（DeepSeek / OpenAI 兼容）

复制 `.env.example` 为 `.env`，填写：

```dotenv
AI_ENABLED=true
AI_API_KEY=你的DeepSeek_API_Key
AI_BASE_URL=https://api.deepseek.com/v1
AI_MODEL=deepseek-chat
AI_TIMEOUT_SECONDS=60
AI_USE_JSON_MODE=true
```

其他 OpenAI 兼容服务只需替换 `AI_BASE_URL`、`AI_MODEL` 和 Key。接口地址支持：

- `https://api.deepseek.com/v1` → 自动补 `/chat/completions`；
- 或直接填写完整的 `.../chat/completions`。

> 如果推荐页显示“AI 接口暂时不可用”，页面会给出经过脱敏的原因（例如 `HTTP 401`、`HTTP 402`、余额不足、Key 不完整等），不会再把它误写成“未配置 AI 接口”。DeepSeek Key 通常以 `sk-` 开头；修改 `.env` 后必须重启 Flask，再点击“重新生成推荐”。启动终端也会对疑似缺少 `sk-` 前缀的 DeepSeek Key 给出提示。

推荐池和缓存可通过 `.env` 调整：`AI_CANDIDATE_LIMIT`（单次最多送入模型的赛事数，默认 40）、`AI_MIN_REAL_ACTIVE`（非示例活跃赛事达到多少条才排除示例数据，默认 8）、`AI_CACHE_TTL_HOURS`（缓存有效期，默认 24）。

推荐流程在 [`campuscomp/services/ai_recommender.py`](campuscomp/services/ai_recommender.py)：

1. 读取当前学生画像：年级、专业、技能、兴趣赛道、证书奖项、竞赛/项目经历、参赛目标、每周投入、组队偏好和期望赛事级别；
2. 从数据库筛选可推荐池：先排除信息页（报名办法/考试内容等）、已过截止时间的赛事，以及“没有截止时间且发布超过 180 天”的疑似过期赛事；未截止的非示例赛事达到阈值（默认 8 条）时优先只使用非示例赛事，否则用示例赛事兜底；超过数量上限（默认 40 条）时用本地规则预排序；
3. 调用模型并要求只返回 JSON：`competition_id`、`match_score`、`reason`；
4. 服务端校验赛事 id 是否真实存在、分数范围、理由是否为空；
5. 用“画像哈希 + 可推荐赛事池 + AI 配置指纹（provider/model/Key 摘要/Prompt 版本）”作为缓存键，并受 TTL 约束，写入 SQLite；
6. 模型不可用时回退到本地规则评分，并在页面标明是 AI 结果还是本地规则回退；本地规则会综合专业、技能、兴趣赛道、参赛目标、经历/证书关键词、期望级别、组队偏好和每周投入时间给出分数和理由，且不允许把学生没有的经历写进理由。

示例输出结构：

```json
{
  "summary": "整体建议",
  "recommendations": [
    {
      "competition_id": 1,
      "match_score": 91,
      "reason": "你的专业和 Python 技能与赛事方向相关。"
    }
  ]
}
```

实现说明：**AI 只负责匹配和解释，最终赛事信息仍来自数据库，报名资格和截止时间以官方通知为准。**

### AI 推荐评估

运行下面的脚本会读取当前 `recommendation_cache`，与本地规则 Top 5 做对照，并输出报告到 [`docs/RECOMMENDATION_EVAL.md`](docs/RECOMMENDATION_EVAL.md)：

```powershell
python evaluate_recommendations.py
```

评估指标包括：有效/无效/重复赛事 id、来源数量与分布、分类分布、平均/最高/最低匹配分、已截止/示例占比、可推荐池覆盖率，以及与本地规则 Top 5 的重合比例。当前报告（2026-12-19 16:08）显示：`student` 的 DeepSeek 结果 5/5 有效、0 条已截止/示例、覆盖 2 个来源、平均分 58.6、与本地规则 Top 5 重合 1 条（20%），可推荐池 17 条。该脚本不调用模型、不修改数据库，适合在改动 Prompt、画像或数据后重复运行。

## 赛事详情与报名入口

详情页现在以“参赛决策”为中心重新设计，**不再展示来源、抓取时间、入库时间、来源页面等追溯信息**；这些字段仍保留在管理后台的原始抓取记录中，供后台排查数据链路时使用。

- **直接报名/官方入口**：详情页头部和侧栏都有“报名入口”按钮，按入口类型优先级使用 `registration_url`（直达报名/参赛页面），其次 `official_url`（官方页面），再回退到可点击的原始报名通知；示例数据会明确显示“示例赛事”，不会伪造报名链接。外部链接在新标签页打开。
- **完整介绍**：新增 `detail_content` 字段，展示从来源详情页/API 提取的完整正文，替代原先只有一两句的摘要；没有正文时回退到 `summary`。
- **关键信息**：报名开始、报名/投稿截止、比赛时间（大学生竞赛信息网提供 `event_start`/`event_end`）、主办方、分类、标签和报名状态统一呈现。
- **报名提示**：详情页新增通用核对清单（资格、时间、材料、渠道），明确说明具体要求以官方通知为准。
- **旧库兼容**：新增字段通过 `init_db` 自动 `ALTER TABLE` 补齐，不需要删库；中文日期和报名链接在入库时统一归一化。

当前 134 条数据中：外部 123 条里有 85 条直达报名/参赛页、37 条官方页面、1 条仅通知原文；示例数据 11 条；134/134 都有可展示的详细介绍。172 来源的候选条目（含已有赛事刷新）会读取公开详情页，沿用 1.2 秒请求间隔；竞赛通知网和大学生竞赛信息网在列表/API 抓取中提取正文与报名链接。仍有 7 条真实赛事缺少明确的报名/投稿截止时间（来源未给出可确认日期，页面显示“待确认”），5 条缺少主办方；6 条报名指南/考试内容/征集通知信息页已从赛事库清理，原始抓取记录仍可在后台查看。

## 我的画像（竞赛档案）

画像页按“基础信息 / 能力与经历 / 参赛偏好”组织，采用更紧凑的双栏布局，保留标签和卡片交互，去掉大面积深色装饰、完成度圆环和重复的实时预览面板。

- **基础信息**：显示名称、年级、专业、学校、学历层次、毕业年份；学校与学历用于资格匹配；
- **能力与经历**：技能标签编辑器（可增删、快捷推荐，最多 12 个）、证书与奖项、竞赛与项目经历；
- **参赛偏好**：参赛目标、期望赛事级别、每周可投入时间、组队偏好、兴趣赛道和补充方向；
- **资料完整度**：按 11 个资料项（含学校与学历）计算百分比和缺失项，填写后随保存更新；页面还会显示技能、兴趣、证书、订阅数量；
- **邮件提醒**：可填写通知邮箱并开启/关闭邮件提醒；邮箱只用于通知，不发送给 AI；
- **数据与 AI**：用户表新增 `experience`、`certificates`、`competition_goals`、`weekly_hours`、`team_preference`、`preferred_levels` 字段；AI 画像输入会带上这些内容，提示词会结合目标、时间、组队和级别进行匹配，并明确禁止编造经历/证书；画像变化后旧推荐缓存自动失效；
- **旧库兼容**：新增用户字段通过 `init_db` 自动 `ALTER TABLE` 补齐，不需要删库。

## 进阶功能：多截止项、竞赛日历、资格匹配与邮件 Outbox

在保留原有抓取、画像和推荐链路的前提下，新增了四项可独立验证的能力。更完整的数据模型、接口和边界见 [FEATURES_V2.md](docs/FEATURES_V2.md)。

- **多截止项与改期**：新增 `competition_deadline` 和 `deadline_change`。一个赛事可以同时保存报名/投稿、校赛/校内、作品/材料提交、初赛/复赛/决赛、比赛开始/结束等时间点；详情页按时间线展示，报名类截止项在 7 天内生成提醒。爬虫发现同一截止项日期变化时记录改期，并通知订阅者。
- **竞赛日历**：`/calendar` 提供月历和当月时间线，支持“全部赛事 / 我的订阅”切换；`/calendar.ics` 可导出 ICS。日期按北京时间展示，时间不明确的赛事不会被硬塞进某一天。
- **资格硬约束**：画像新增学校、学历层次、毕业年份；赛事从原文保守提取 `degree_levels / grades / majors_include / team_min / team_max` 等条件。判定分为 `eligible / ineligible / unknown`，只有明确不符合才从 AI 推荐池排除，未公布时保留并提示核对。详情页显示资格状态、理由和原文依据。
- **邮件 Outbox**：站内通知写入成功后按用户邮箱偏好同事务入队 `outbox`；管理员后台可点击“处理待发邮件”，也可运行 `python process_outbox.py`。默认 `EMAIL_PROVIDER=console` 只打印到终端，配置 SMTP 后可真实发送；失败记录原因并按退避重试，支持去重和最大尝试次数。

启动时会自动：

```text
init_db → 补齐新表/新字段 → 回填多截止项 → 回填资格条件
```

旧数据库不需要删除；不明确的资格和时间保持为空/待确认，不生成猜测数据。详细配置项见 `.env.example` 和 [FEATURES_V2.md](docs/FEATURES_V2.md)。

## 安全基线

- **CSRF**：所有 POST 表单都带 `csrf_token`；管理员爬虫 JSON 请求通过 `X-CSRFToken` 头校验；失败返回 400，不会执行写操作。
- **限流**：进程内滑动窗口限流，覆盖登录失败（IP+用户名、IP）、注册、AI 生成和管理员启动爬虫；超限返回 429。阈值可在 `.env` 中调整。
- 多人共用一个出口 IP 时，可调高 `LOGIN_IP_MAX_ATTEMPTS`、`REGISTER_MAX_ATTEMPTS`；本地单人使用保持默认即可。
- **安全响应头**：CSP、`X-Frame-Options: DENY`、`X-Content-Type-Options: nosniff`、`Referrer-Policy`、`Permissions-Policy`；HTTPS 下附加 HSTS；HTML 响应 `Cache-Control: no-store`。
- **会话**：Cookie `HttpOnly` + `SameSite=Lax`，有效期默认 24 小时；`SESSION_COOKIE_SECURE` 在本地 HTTP 默认关闭，HTTPS 部署时改为 `true`。本地 `.env` 的 `SECRET_KEY` 已轮换为随机值，`.env.example` 仍是占位值。
- **请求大小**：`MAX_CONTENT_LENGTH` 默认 1 MB，超限返回 413。

> 以上是当前本地运行的安全基线。正式公网部署仍需关闭 `DEMO_MODE`、移除/修改默认账号、实现密码找回和邮箱验证，并将限流迁移到 Redis/网关、正确配置代理 IP。抓取器已实现逐跳重定向校验、域名/路径白名单和私网 IP 拦截，后续仍需补充响应内容类型限制，并将 172 的 HTTP 来源替换为可信 HTTPS 来源。已知残余风险见 [PROJECT_REVIEW.md](docs/PROJECT_REVIEW.md)。

## 爬虫配置与采集链路

来源配置位于 [`sources.json`](sources.json)：

```json
{
  "user_agent": "Mozilla/5.0 ... CampusCompCourseBot/1.0",
  "request_interval_seconds": 1.0,
  "respect_robots": true,
  "sources": [
    {
      "id": "jingsaitongzhi",
      "name": "竞赛通知网（第三方聚合页）",
      "kind": "http",
      "parser": "jingsaitongzhi",
      "enabled": true,
      "list_url": "https://jingsaitongzhi.com/notices",
      "base_url": "https://jingsaitongzhi.com"
    }
  ]
}
```

当前内置来源：

1. **竞赛通知网（第三方聚合页，启用）**：自定义解析器，支持从列表发现通知、从详情提取标题、摘要、日期、正文、“查看原文”链接和正文中的报名入口；robots.txt 允许访问 `/notices`，不访问 `/api/` 和后台。仅用于学习与研究。
2. **大学生竞赛信息网，启用**：使用页面同源公开 API `/api/tournaments/list` 按 `page/size` 翻页（默认最多 2 页）读取结构化赛事，保留标题、主办方、分类、报名起止时间、完整介绍、比赛时间和公开报名页链接（`/events/{id}/registration`）；重复抓取时会刷新已有赛事字段。robots.txt 为 `Allow: /`，不下载附件，不绕过登录。
3. **我爱竞赛网，默认停用，需站点授权**：已实现 `w52jingsai` 解析器（`/bisai/` 列表 + `<base>` 相对链接 + GBK 编码 + 标题过滤），并用合成数据与真实页面验证过结构。**但该站《用户协议》第八条第 21 款禁止未经许可使用爬虫等程序获取平台信息**；robots.txt 允许公开页面不等于授权，因此默认 `enabled=false`，在取得站点许可前不要启用。若已获得授权，把 `sources.json` 中该来源的 `enabled` 改为 `true`。
4. **全国大学生比赛信息网（172 校园活动网），启用**：读取 7 个公开分类列表（默认每个栏目最多 2 页），按发布时间优先、过滤“喜报/攻略/汇总”等非通知内容；对候选条目读取公开详情页，补齐正文、官方链接、明确的报名入口和截止时间；刷新已有赛事时会重新读取详情。该站只提供 HTTP，HTTPS 证书校验失败；学习研究场景可启用，正式发布前应确认授权并优先使用可信 HTTPS 来源。
5. **校园竞赛通知（本地示例来源，启用）**：读取 [`fixtures/campus_competitions.html`](fixtures/campus_competitions.html)，展示 `kind=fixture` 和通用 CSS 选择器解析，不依赖网络；入库时标记为示例数据（`is_demo=1`），不参与 AI 推荐池和新赛事摘要，也不进入自动抓取。
6. **高校竞赛通知页（配置示例，未启用）**：展示如何配置一个真实高校列表页的 `selectors` 和 `detail_selectors`。启用前请先确认目标网站的 robots、条款和学校采集许可。

来源类型、当前启用状态、协议和合规边界统一记录在 [docs/SOURCE_COMPLIANCE.md](docs/SOURCE_COMPLIANCE.md)；新增聚合来源应先补台账，再合并和启用。

2026-12-19 实测（自动批次 #4，启用 3 个自动来源）：**竞赛通知网 8 条、大学生竞赛信息网 48 条、172 校园活动网 67 条**。其中 172 分类列表翻 2 页发现 122 个候选、过滤 7 条、检查 60 条，新增 22 条、更新 4 条；大学生竞赛信息网 API 翻 2 页拿到 48 条，新增 18 条（多为已截止历史赛事）、重复 30 条；竞赛通知网 8 条全部重复。自动批次共新增 40 条、更新 25 条、重复 72 条、错误 0 条；更新包含抓取前从已存详情正文补全的 21 条（截止 15、报名开始 9、主办方 7）。数据库共 134 条：外部 123 条（172 67、大学生竞赛信息网 48、竞赛通知网 8），示例 11 条（8 条种子示例 + 3 条本地示例）；已清理 6 条“报名指南/考试内容/征集通知”信息页，原始抓取记录仍保留。真实赛事中 22 条可报名/待确认、101 条已截止；缺报名/投稿截止 7 条、缺主办方 5 条；截止覆盖率 94%；报名入口 85 条直达、37 条官方页面、1 条仅通知原文、0 条无外链。AI 推荐池当前 17 条（5 条“无截止且发布超过 180 天”的疑似过期赛事已排除）；最新真实模型 5/5 推荐均来自外部（3 条 172、2 条竞赛通知网），Prompt 约 0.8 万字符，与本地规则 Top 5 重合 1 条（20%）。本次未启用我爱竞赛网；此前在临时库中验证过 52 来源结构。

通用解析器通过 CSS 选择器映射：

```json
{
  "item": "article.notice-card",
  "title": ".notice-title",
  "link": ".notice-title a",
  "organizer": ".organizer",
  "category": ".category",
  "summary": ".summary",
  "tags": ".tag",
  "registration_start": ".registration-start",
  "registration_deadline": ".deadline",
  "published_at": ".published"
}
```

新增来源还可以使用这些可选字段：

- `list_urls`：一个来源抓多个分类列表页；
- `include_title_keywords` / `exclude_title_keywords`：聚合站的标题筛选，过滤志愿者招募、演出、汇总、喜报、含金量解读等非竞赛通知；
- `max_items`：单次最多处理/入库的候选条数；
- `max_pages`：API 或列表翻页上限（大学生竞赛信息网、172 分类列表默认 2 页）；
- `page_size`：API 每页条数（大学生竞赛信息网默认 30）；
- `auto_crawl`：是否参与每日自动抓取；本地示例来源设为 `false`；
- `refresh_existing`：是否重新读取已有赛事并更新字段；示例来源设为 `false`，真实来源默认开启；
- `requires_permission`：在后台显示“需站点授权”提示；是否真正启用仍由 `enabled` 控制；
- `api_url`：使用站点公开 JSON API 的来源（如大学生竞赛信息网）配置；
- `fetch_detail`：列表解析器支持抓详情时，是否为候选条目补正文/报名入口（172 来源默认开启）；开启 `refresh_existing` 时会同时刷新已有条目的字段。
- 解析结果来自列表摘要时，若摘要未写全年份，会结合该条发布时间推断年份。

顶层的 `user_agent`、`request_interval_seconds`、`respect_robots` 会下发给每个来源；检查 robots.txt 时使用 `CampusCompCourseBot` 机器人身份，而不是 User-Agent 里的浏览器兼容字段。

### 自动抓取、字段更新与数据质量

- **自动调度**：`python app.py` 启动后，[`scheduler.py`](campuscomp/services/scheduler.py) 在单进程内按 `AUTO_CRAWL_TIME`（默认每天 08:30）启动爬虫；错过当天时间且当天还没有自动批次时，会在启动延迟后补跑一次；可用 `AUTO_CRAWL_ENABLED=false` 关闭。
- **启动重试**：自动任务因已有批次或数据库异常启动失败时，按 `AUTO_CRAWL_RETRY_ATTEMPTS` 和 `AUTO_CRAWL_RETRY_DELAY_SECONDS` 重试；单个来源失败时按 `CRAWL_SOURCE_RETRIES` 和 `CRAWL_RETRY_DELAY_SECONDS` 重试，日志会记录每次失败与重试成功。
- **更新已有赛事**：按 `detail_url` 找到已有赛事后，比较并更新标题、主办方、分类、标签、简介、报名起止/截止时间、报名入口、官方链接、正文、比赛时间、发布时间等字段；空值不会覆盖已有正文和报名入口，失败详情页抓取也不会清空此前补齐的信息。运行记录新增 `updated_count` 和触发方式 `trigger`（自动/手动）。
- **补齐旧数据**：每次抓取前会从已存详情正文再尝试补全缺失的报名开始、截止时间和主办方；172 详情页提供正文的赛事也会在刷新时更新。
- **截止时间识别**：在“报名时间/报名截止”之外，支持“投稿时间/投稿截止”“提交截止”“答题时间”“参赛时间”“征集时间”“某日前提交报名表”等写法，并排除比赛时间、评审时间、报名结束后等误匹配；页面使用“报名/投稿截止”表达这一更宽口径。
- **报名入口质量**：详情页按“直达报名/参赛页 → 官方页面 → 原始通知”优先级展示；后台按直达、官方、原文、无外链统计当前真实赛事。
- **单进程边界**：内置调度线程只适合单进程 Flask 运行；多 worker 或多实例部署时应改用外部调度（如系统任务计划、Celery Beat）并加跨进程锁。

### 请求与合规策略

- [`campuscomp/services/fetcher.py`](campuscomp/services/fetcher.py) 设置明确的 User-Agent、`Accept-Language` 和请求间隔；
- 每次 HTTP 来源都会检查 robots.txt，遇到 401/403/429 或登录/验证码要求停止；
- 限制响应大小与请求超时，不绕过登录、验证码、访问控制和反爬；
- 只保存公开通知的标题、元数据、摘要和原文链接；不下载、不转载附件；
- 代码中已注明：仅用于学习与研究，正式采集前应确认来源授权，对外发布以官方通知为准。
- **robots.txt 允许不等于版权或采集授权**：我爱竞赛网《用户协议》第八条第 21 款明确禁止未经许可的爬虫采集，因此该来源虽已写好解析器，但默认停用；启用前请先取得站点许可。
- 172 校园活动网当前只支持 HTTP；当前可以访问，但 HTTP 无法保证传输完整性，正式环境应替换为有 HTTPS 的授权来源。
- 大学生竞赛信息网使用页面同源公开 API；来源已登记在 `sources.json` 的 `notes` 中，正式使用前同样应核对站点条款和学校采集规范。

### 可选 Playwright

当某个来源的页面必须由浏览器渲染时，在 `sources.json` 对应来源加：

```json
{ "use_playwright": true }
```

然后安装可选依赖：

```powershell
pip install -r requirements-playwright.txt
playwright install chromium
```

默认的竞赛通知网和本地示例来源都不需要 Playwright；当前使用 requests + BeautifulSoup 即可。

### 清洗和去重

[`campuscomp/services/cleaning.py`](campuscomp/services/cleaning.py) 处理：

- 全角/半角空格、换行、零宽字符清理；
- 日期写法统一为 `YYYY-MM-DD` 或 `YYYY-MM-DD HH:MM`；
- 解析“报名时间：某日—某日”和“报名截至/截止某日”；支持“投稿时间”“提交截止”“答题时间”“参赛时间”“征集时间”“某日前提交报名表”等写法，也支持“即日起至 12 月 31 日”“12 月 19 日报名截止”“截止时间：某日”等；会自动排除比赛/评审时间等误匹配，并结合摘要、标题、页面正文、详情正文和发布时间补全；
- 纯日期或 `00:00` 截止统一视为当天 23:59 有效，状态徽章、列表排序和截止提醒保持一致，不会在截止日 00:00 就判“已截止”；
- 从列表摘要、页面正文和详情正文中抽取“主办单位：……”以及“主办单位 中国 xx 协会”等无冒号写法；
- 先用来源分类映射和标题/标签推断赛事分类，长摘要只作兜底，降低“材料提交”“创业项目”等通用词导致的误分类；
- 提取技能关键词作为标签；
- 用 `detail_url` 唯一键去重；相同 URL 再次出现时进入字段更新比较，字段无变化才计为重复；新增、更新、重复均写入爬虫日志和运行记录；
- 额外使用**跨来源标题指纹**做启发式去重：去掉营销前缀、通知/章程等尾部和标点，但保留“第五届”等届次和“校赛/国赛/本科组”等层级标记。它只比较非示例数据，避免示例数据挡住真实数据；日志会显示“跨来源标题指纹重复”。该规则是启发式的，不能替代后续的官方链接/内容指纹主键。

## 数据库设计

SQLite 表结构在 [`campuscomp/schema.sql`](campuscomp/schema.sql)，启动时自动建表。

| 表 | 作用 |
|---|---|
| `user` | 学生/管理员账号、密码哈希、学校、学历层次、毕业年份、邮箱和邮件开关、年级、专业、技能、兴趣赛道、证书奖项、竞赛经历、参赛目标、每周投入、组队偏好和期望级别 |
| `competition` | 赛事标题、主办方、报名开始/截止、报名入口、比赛时间、资格条件 JSON、来源 URL、详情 URL、分类、标签、简介、完整介绍、抓取时间 |
| `subscribe` | 学生与赛事的订阅关系，`(user_id, competition_id)` 唯一 |
| `notification` | 新赛事、截止提醒、系统消息；记录未读/已读状态和去重键 |
| `recommendation_cache` | AI 推荐结果、提供方、模型、画像哈希和赛事目录哈希 |
| `crawl_run` | 每次自动/手动批次的状态、新增/更新/重复/错误计数和触发方式 |
| `crawl_log` | 每个批次的逐行日志 |
| `crawl_item` | 每条清洗前原始解析记录 JSON 与入库状态 |
| `competition_deadline` | 多截止项：类型、名称、开始/截止时间、精度、是否主要截止和原文依据 |
| `deadline_change` | 改期记录：变更前后时间、检测时间，用于详情页时间线和订阅通知 |
| `outbox` | 邮件队列：收件人、主题/正文/链接、去重键、状态、尝试次数、下次重试时间和错误原因 |

字段样式：

```text
user(id, username, password_hash, role, display_name, school, degree_level,
     graduation_year, email, email_enabled, grade, major, skills,
     interest_tracks, experience, certificates, competition_goals,
     weekly_hours, team_preference, preferred_levels, created_at, updated_at)

competition(id, title, organizer, category, tags, summary,
            registration_start, registration_deadline, registration_url,
            event_start, event_end, detail_url, official_url, detail_content,
            eligibility_json, source_name, source_url, published_at,
            fetched_at, is_demo, created_at, updated_at)

subscribe(id, user_id, competition_id, created_at)

notification(id, user_id, competition_id, type, title, content, link,
             is_read, read_at, dedupe_key, created_at)

recommendation_cache(user_id, profile_hash, catalog_hash, provider, model,
                     result_json, created_at)

crawl_run(id, status, source_count, new_count, updated_count,
          duplicate_count, error_count, trigger, started_at, finished_at, message)

competition_deadline(id, competition_id, kind, label, start_at, due_at,
                     precision, is_primary, evidence_text, source_url,
                     created_at, updated_at)

deadline_change(id, competition_id, deadline_id, kind, label, old_start_at,
                new_start_at, old_due_at, new_due_at, detected_at, created_at)

outbox(id, user_id, notification_id, channel, to_email, subject, body, link,
       dedupe_key, status, attempts, max_attempts, next_attempt_at,
       last_error, provider, provider_message_id, created_at, sent_at)
```

额外增加的 `crawl_run`、`crawl_log`、`crawl_item`、`recommendation_cache` 用于满足“日志、原始数据、AI 缓存”的后台排查与展示需求；`crawl_item.status` 支持 `inserted` / `updated` / `duplicate` / `failed`。

## 代码结构

```text
campuscomp-flask/
├── app.py                       # python app.py 入口
├── config.py                    # 环境变量 / AI / 路径配置
├── requirements.txt             # Flask + requests + BeautifulSoup + dotenv
├── requirements-dev.txt         # 测试依赖
├── requirements-playwright.txt  # 可选浏览器渲染依赖
├── sources.json                 # 多个来源网址及 CSS 选择器
├── evaluate_recommendations.py  # 生成 AI 推荐评估报告
├── process_outbox.py            # 命令行处理待发邮件
├── reset_demo.py                # 重置本地数据库
├── start.bat                    # Windows 一键启动
├── campuscomp/
│   ├── __init__.py              # Flask 应用工厂、模板上下文、过滤器
│   ├── schema.sql               # SQLite 表结构
│   ├── db.py                    # 连接与建表
│   ├── seed.py                  # 默认账号、示例赛事、订阅与通知
│   ├── decorators.py            # 登录与管理员权限
│   ├── utils.py                 # 文本/日期/URL 工具
│   ├── blueprints/              # 页面和业务接口
│   └── services/
│       ├── fetcher.py           # 请求头、请求间隔、robots、Playwright
│       ├── parsers.py           # 选择器/API/列表分页与各来源解析器
│       ├── cleaning.py          # 清洗、日期/截止、主办方、分类、标签、信息页判断
│       ├── deadlines.py         # 多截止项抽取/同步、改期记录、日历事件
│       ├── eligibility.py       # 资格条件抽取、三态判定与回填
│       ├── outbox.py            # 邮件入队、provider、重试与处理
│       ├── crawler.py           # 后台抓取、更新已有赛事、重试、日志、通知
│       ├── scheduler.py         # 每日自动抓取、补跑与启动重试
│       ├── data_quality.py      # 数据质量快照、旧字段补全、信息页清理
│       ├── recommendation_eval.py # 推荐结果评估指标
│       ├── catalog.py           # 搜索、分页、订阅查询
│       ├── notifications.py     # 新赛事摘要、截止提醒与改期通知
│       ├── security.py          # CSRF、安全响应头、进程内限流
│       └── ai_recommender.py    # Prompt、JSON 校验、缓存、回退
├── templates/                   # Jinja2 页面（带实现注释）
├── static/                      # 编译后的 Tailwind、JS、Logo
├── fixtures/                    # 本地示例 HTML
├── docs/                        # 页面截图和项目审查报告
└── tests/                       # pytest 测试
```

## 页面与接口

| 路径 | 说明 |
|---|---|
| `/` | 首页、流程、赛事概览、AI 入口 |
| `/competitions` | 搜索、分类筛选、分页 |
| `/competitions/<id>` | 赛事详情、报名入口、完整介绍、订阅 |
| `/calendar` | 竞赛日历：多截止项与比赛时间，支持全部/我的订阅 |
| `/calendar.ics` | 导出 ICS 日历（全部或已登录用户的订阅） |
| `/profile` | 基础信息、能力与经历、参赛偏好、资料完整度与订阅 |
| `/recommendations` | 展示 AI 推荐与缓存 |
| `POST /recommendations/generate` | 生成并缓存推荐 |
| `/notifications` | 新赛事、截止提醒 |
| `/admin` | 自动/手动抓取、数据质量、运行记录、实时日志和原始抓取数据 |
| `POST /admin/crawl/start` | 接口形式启动爬虫，返回批次 id |
| `GET /admin/crawl/status/<id>` | 查询批次状态与逐行日志 |
| `POST /admin/outbox/process` | 管理员处理待发邮件（表单） |

## 测试

```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

测试覆盖：

- 首页、赛事搜索、分类筛选、分页；
- 登录、注册、画像保存；
- 画像页资料完整度、技能标签编辑、证书奖项、竞赛经历、参赛目标、每周投入、组队偏好和期望级别结构；
- 订阅/取消订阅、截止提醒和通知已读；
- 本地示例来源抓取、去重、原始数据和管理员权限；
- 三个新来源的列表/API 解析、标题筛选、无年份日期推断、主办方抽取、来源分类映射；
- 大学生竞赛信息网 API 分页、172 分类列表翻页（下一页链接）、分页上限与候选数量；
- 已有赛事字段更新：标题/简介/截止时间/主办方更新、空详情和空报名入口不被覆盖、`updated_count` 和 `crawl_item=updated`；
- 跨来源标题指纹去重（不同详情 URL、同一赛事的通知/章程变体只入库一条）；
- 自动抓取调度：每日时间计算、自动来源筛选（排除示例来源和停用来源）、错过定时补跑、启动失败重试、运行记录 `trigger=auto`；
- 来源抓取失败重试与日志、管理员后台自动抓取/数据质量面板；
- 截止时间新写法（投稿/提交/答题/参赛/征集、同月区间、某日前提交报名表）与防误匹配；从详情正文补全缺失字段；信息页识别与清理；数据质量汇总；
- AI 接口返回校验、非法 id 过滤、缓存；
- AI 推荐池：非示例/未截止优先、示例兜底、过期排除、Top-N 预排序、AI 配置指纹与 TTL；
- AI 推荐池排除信息页、本地回退使用参赛目标/经历/证书/级别/组队/每周投入；推荐评估指标（有效 id、来源多样性、本地规则重合度等）；
- AI 失败时区分“未配置”和“已配置但调用失败”，显示脱敏错误原因且 401 不重复请求；
- AI 返回非对象 JSON、布尔分数、无穷大分数时安全回退，不抛 500；
- 截止日 23:59 语义、纯日期/00:00 归一、日期边界用例、过期赛事不进新赛事摘要；
- 顶层来源默认配置生效、robots 专属规则按机器人身份检查；
- CSRF 表单/JSON 头校验、全站 POST 表单令牌检查、登录/注册/AI/爬虫限流、安全响应头；
- 详情页报名入口优先级、完整正文、来源追溯移除、已截止状态文案、172 详情与纯文本官网兜底、旧库字段自动迁移；首页/AI 推荐页的界面文案清理；
- 报名日期抽取、分类和清洗辅助函数；
- 多截止项抽取（校赛/提交/初赛/决赛/范围）、改期检测、订阅者改期通知、多截止项提醒、日历月视图和 ICS 导出；
- 资格条件抽取（学历/年级/专业/团队、硕士与研究生区分、本科上下文不误含研究生）、三态判定、未知项不误筛、AI 候选池过滤、画像扩展字段与详情页资格展示；
- 邮件 Outbox 入队去重、邮箱开关、失败重试/永久失败、管理员触发、disabled 通道与 console 默认通道；
- 旧库新表/新列/回填迁移。

测试不访问外部 AI 接口或外部站点；新来源测试使用合成 HTML/JSON，AI 单元测试使用 Mock 响应。真实来源抓取通过管理员后台手动验证，2026-12-19 自动批次 #4（3 个来源，新增 40、更新 25、重复 72）也已实际跑通；本地示例来源和接口测试作为可重复回归。

本次交付在 Windows + Python 3.12 环境下实测：`121 passed`。GitHub Actions 后端测试工作流已加入主线并执行 `python -m pytest -q`；依赖版本锁定和浏览器端到端测试在独立 PR 中准备，合并前不计入主线结果。如果本机装有与当前 Python 不兼容的第三方 pytest 插件（例如 Hydra），可用下面的命令只运行项目需要的测试：

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
python -m pytest -q
```

并在 2026-12-19 对首页、赛事广场、详情、画像、AI 推荐、通知中心和管理后台进行了浏览器截图回归。

## 重新编译 Tailwind CSS

仓库已包含编译后的 `static/css/app.css`，运行 Python 项目不需要 Node。如果修改了 Tailwind 类名：

```powershell
pnpm install
pnpm run css:build
```

或者使用 npm：

```powershell
npm install
npm run css:build
```

## 当前边界与后续优化

- 这是一个单进程 Flask 项目，爬虫、每日调度和邮件 Outbox 处理都可以在同一台机器上运行，但不适合生产并发；生产环境应改 Celery/RQ/定时任务和独立 Worker，并加跨进程锁。自动抓取只有在通过 `python app.py` 启动时才生效；邮件 Outbox 默认需要管理员按钮或 `python process_outbox.py` 触发。用其他 WSGI/Flask 启动方式时需改为外部调度。
- 登录使用本地账号和 session；已加入基础 CSRF、限流、安全响应头和会话配置，但仍未实现邮箱验证码、找回密码、多因素认证、分布式限流和生产级权限体系；部署到公网前必须补齐。如果 `.env` 仍使用示例 `SECRET_KEY`，启动会告警，分享/公网发布前请改成随机长串并修改默认账号密码。
- 多截止项和资格条件来自公开原文的规则抽取，不能覆盖所有自然语言写法；无法确认时保留“待确认/资格待确认”，不会生成猜测日期或默认判定不符合。当前没有“人工审核发布/版本证据”流程，资格结果用于推荐过滤和风险提示，最终仍以官方通知为准。
- 邮件 Outbox 默认 `EMAIL_PROVIDER=console`，只打印不真实发信；没有邮箱验证码、退信处理、打开率统计和后台常驻 worker。SMTP 配置需要自行测试；生产环境请将 worker 与 Flask 进程分离，并增加监控和重试告警。
- AI 推荐需要自行申请 DeepSeek 或其它 OpenAI 兼容 API Key；没有 Key 时使用本地规则回退，不代表真实模型效果。
- AI 调用失败时页面会显示脱敏原因（HTTP 状态、网络/解析错误等），并在没有 Key 时明确区分为“未配置可用 AI 接口”；推荐评估报告见 [`docs/RECOMMENDATION_EVAL.md`](docs/RECOMMENDATION_EVAL.md)，成本/用量记录和人工反馈仍是后续项。
- 赛事库同时包含示例赛事和真实抓取赛事；AI 推荐池优先使用未截止的真实赛事，示例数据仅在真实活跃赛事不足时兜底（页面显示“示例”）。登录和浏览时仍可能看到示例赛事，便于离线查看和搜索状态展示。
- 第三方聚合站页面会变化，专用解析器也可能需要随站点改版维护；正式项目应优先官方来源，并在来源登记中记录授权、robots、频率和留存策略。当前 172 来源仅 HTTP、52 来源未获授权，均不适合直接用于公网生产。
- 仍有 7 条真实赛事缺少可确认的报名/投稿截止时间、5 条缺少主办方，页面会显示“待确认/来源页面未注明”；这些来源没有给出可抽取的明确字段，不能靠猜测补齐。6 条报名指南/考试内容/征集通知信息页已从赛事库清理；未来抓取会通过信息页过滤规则跳过同类标题。
- 页面上的日期和报名要求请始终以官方原文为准。

更完整的代码审查和优化路线图见 [`docs/PROJECT_REVIEW.md`](docs/PROJECT_REVIEW.md)，推荐质量评估见 [`docs/RECOMMENDATION_EVAL.md`](docs/RECOMMENDATION_EVAL.md)，新增功能设计见 [`docs/FEATURES_V2.md`](docs/FEATURES_V2.md)，当前实现范围见 [`docs/IMPLEMENTATION_SCOPE.md`](docs/IMPLEMENTATION_SCOPE.md)，来源台账与合规边界见 [`docs/SOURCE_COMPLIANCE.md`](docs/SOURCE_COMPLIANCE.md)，C 部分实现说明见 [`docs/CPART.md`](docs/CPART.md)。
