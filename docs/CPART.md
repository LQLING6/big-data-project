# C 部分实现说明（当前 Flask 主线）

> 本文只描述当前 Flask 主线的实际实现。早期 FastAPI 分支中的 C1–C5 原型已随主线重构淘汰，不作为当前 Flask 版本的已完成功能。

## 1. C 部分定位

当前 C 部分对应 F01–F04 的采集与数据工程能力，负责把公开赛事来源转换为可供搜索、数据质量统计和推荐使用的结构化赛事记录。

## 2. F01：来源配置、校验与抓取边界

相关代码：

- `campuscomp/services/sources.py`：读取 `sources.json`，校验必填字段、URL、解析器、路径白名单和来源 ID 唯一性；
- `campuscomp/services/fetcher.py`：设置 User-Agent、请求间隔、robots、超时、响应大小、重定向次数和访问限制处理；
- 对初始地址和每次重定向检查协议、域名、允许路径和解析后的私网 IP；
- 遇到 401/403、验证码/登录页或 429 时停止或退避；
- 测试：`tests/test_f01_source_config_fetch.py`。

## 3. F02：多来源解析与分页

相关代码：

- `campuscomp/services/parsers.py`：提供竞赛通知网、大学生竞赛信息网、172 校园活动网、我爱竞赛网解析器和通用 CSS 选择器解析器；
- 支持公开 API 分页、分类列表“下一页”、标题过滤、日期推断、详情页正文和报名/官方链接提取；
- 测试：`tests/test_f02_source_parsers.py`、`tests/test_new_sources.py`。

当前来源状态：

- 竞赛通知网、大学生竞赛信息网、172 校园活动网：启用；
- 我爱竞赛网：默认停用，需站点许可；
- `campus-demo`：本地 fixture，不联网；
- 新增聚合来源应在合并前同步登记到 `docs/SOURCE_COMPLIANCE.md`。

## 4. F03：清洗、去重与数据质量

相关代码：

- `campuscomp/services/cleaning.py`：清理标题、摘要、日期、主办方、分类和标签，处理信息页过滤和标题指纹去重；
- `campuscomp/services/data_quality.py`：统计真实赛事、可报名/已截止、缺截止/缺主办方和报名入口类型；
- 对已有赛事按 `detail_url` 更新字段，空值不覆盖已有正文和报名入口；
- 测试：`tests/test_f03_cleaning_quality.py`。

## 5. F04：调度、字段更新与后台

相关代码：

- `campuscomp/services/crawler.py`：执行来源抓取、候选清洗、去重、新增/更新、字段补全和批次日志；
- `campuscomp/services/scheduler.py`：按 `AUTO_CRAWL_TIME` 执行每日自动抓取，支持错过定时后的补跑和启动重试；
- `campuscomp/blueprints/admin.py` 与 `templates/admin/dashboard.html`：展示来源、手动启动、批次状态、实时日志、数据质量和原始抓取数据；
- 测试：`tests/test_f04_crawl_scheduler_admin.py`、`tests/test_updates_scheduler_quality.py`。

## 6. 当前验证结果

- `python -m pytest -q`：当前主线 **121 passed**；
- GitHub Actions 后端测试工作流已加入主线，执行 `python -m pytest -q`；
- 依赖版本锁定和 Playwright 浏览器端到端测试在独立 PR 中准备，合并前不计入主线完成情况；
- 真实站点抓取不放入普通单元测试，普通测试使用合成 HTML/JSON 和本地 fixture。

## 7. 当前未完成、不应写成已实现的 C 部分内容

- 运行时来源准入模式（如 `SOURCE_POLICY_MODE`、`policy_status` 强制门禁）；
- 首个获准官方来源适配器及达到 5 个审核通过来源；
- 字段级证据、通知版本与审核发布（多截止项与改期已实现，见 [FEATURES_V2.md](FEATURES_V2.md)）；
- 通知审核、驳回、修正和发布接口；
- 来源健康检测、连续异常自动暂停和人工恢复；
- 100 条真实通知的双人标注准确率/召回率评估。

上述内容属于原计划中的后续扩展，当前报告应如实标注为尚未实现。
