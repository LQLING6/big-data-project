"""赛知 CampusComp AI · Flask 课程演示项目入口。

启动：
    python app.py

课堂演示默认使用 SQLite，不需要额外安装数据库或 Redis；首次启动会自动建表并写入演示数据。
"""
from __future__ import annotations

import sys

from campuscomp import create_app
from campuscomp.services.scheduler import auto_crawl_status, start_auto_crawler


app = create_app()


if __name__ == "__main__":
    config = app.config
    print("=" * 62)
    print("赛知 CampusComp AI 已启动")
    print(f"访问地址：http://{config['HOST']}:{config['PORT']}")
    print("数据链路：爬虫采集 → 清洗入库 → 用户画像 → AI 推荐")
    if config.get("DEMO_MODE", True):
        print("-" * 62)
        print(
            f"学生演示：{config['DEMO_STUDENT_USERNAME']} / "
            f"{config['DEMO_STUDENT_PASSWORD']}"
        )
        print(
            f"设计专业演示：{config['DEMO_STUDENT2_USERNAME']} / "
            f"{config['DEMO_STUDENT2_PASSWORD']}"
        )
        print(
            f"管理员演示：{config['DEMO_ADMIN_USERNAME']} / "
            f"{config['DEMO_ADMIN_PASSWORD']}"
        )
    if not config.get("AI_API_KEY"):
        print("AI_API_KEY 未配置：推荐页会使用本地规则回退，填写 .env 后自动切换 DeepSeek。")
    elif "deepseek.com" in str(config.get("AI_BASE_URL", "")) and not str(
        config.get("AI_API_KEY")
    ).startswith("sk-"):
        print(
            "提示：DeepSeek API Key 通常以 sk- 开头，请检查是否完整复制；"
            "修改 .env 后需要重启服务。"
        )
    print("=" * 62)
    weak_secrets = {
        "",
        "dev-only-change-me-in-production",
        "change-this-secret-in-your-own-running-copy",
    }
    if (
        str(config.get("SECRET_KEY", "")) in weak_secrets
        or len(str(config.get("SECRET_KEY", ""))) < 16
    ):
        print("提示：当前 SECRET_KEY 是示例/过短值，正式部署前请在 .env 中改为随机长串。")
    start_auto_crawler(app)
    auto_status = auto_crawl_status(app)
    if auto_status["enabled"]:
        print(
            f"自动抓取：每天 {auto_status['time_label']}，"
            f"下次 {auto_status['next_run_at'] or '待计算'}，"
            f"来源 {len(auto_status['source_ids'])} 个"
        )
        if not auto_status["scheduler_running"]:
            print("提示：自动调度器未运行，请使用 python app.py 启动内置调度。")
    else:
        print("自动抓取：未启用（AUTO_CRAWL_ENABLED=false）")
    try:
        app.run(
            host=config.get("HOST", "127.0.0.1"),
            port=int(config.get("PORT", 5000)),
            debug=False,
            threaded=True,
            use_reloader=False,
        )
    except OSError as exc:
        print(f"启动失败：{exc}", file=sys.stderr)
        print("请检查端口是否被占用，可以通过 PORT 环境变量更换端口。", file=sys.stderr)
        raise SystemExit(1) from exc
