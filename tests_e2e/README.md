# 浏览器端到端测试

本目录使用 Playwright 驱动真实 Chromium，覆盖以下完整课堂演示流程：

```text
管理员登录
→ 只选择本地校园竞赛 fixture 并手动启动抓取
→ 等待任务完成并检查后台日志
→ 学生登录
→ 生成并查看本地规则推荐
→ 打开赛事详情并订阅
→ 打开通知中心
```

## 本地运行

```powershell
python -m pip install -r requirements-dev.txt -r requirements-playwright.txt
python -m playwright install chromium
python -m pytest -q tests_e2e
```

说明：

- 端到端测试使用临时 SQLite 数据库，不会修改 `data/app.db`；
- 测试关闭自动调度和外部 AI 调用；
- 手动爬虫步骤只勾选本地 `campus-demo` fixture，不访问真实网站；
- 日常后端测试仍由 `python -m pytest -q` 执行，`pytest.ini` 默认只收集 `tests/`。
