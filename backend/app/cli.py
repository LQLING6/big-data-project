import argparse
import json
import time
from pathlib import Path

from alembic import command
from alembic.config import Config

from app.config import settings


def main():
    parser = argparse.ArgumentParser(description="CampusComp starter tools")
    parser.add_argument(
        "command", choices=["migrate", "init-demo", "import-fixtures", "run-cycle", "worker", "review-notice", "source-readiness", "evaluate-extraction"],
    )
    parser.add_argument("notice_file", nargs="?", type=Path, help="review-notice 接收的公告 JSON 文件")
    parser.add_argument("--dataset", type=Path, help="evaluate-extraction 使用的数据集 JSON")
    parser.add_argument("--output", type=Path, help="评估报告可选输出文件")
    args = parser.parse_args()
    if args.command == "review-notice":
        if args.notice_file is None:
            parser.error("review-notice 需要提供公告 JSON 文件")
        from app.crawlers.review import review_notice
        registry = Path(__file__).resolve().parents[2] / "docs" / "sources" / "registry.csv"
        try:
            notice = review_notice(args.notice_file, registry)
        except (OSError, ValueError) as error:
            parser.error(str(error))
        print(json.dumps(notice, ensure_ascii=False, indent=2))
        return
    if args.command == "source-readiness":
        if args.notice_file is not None:
            parser.error("source-readiness 不接收公告文件")
        from app.crawlers.source_run import source_readiness_report
        registry = Path(__file__).resolve().parents[2] / "docs" / "sources" / "registry.csv"
        print(json.dumps(source_readiness_report(registry), ensure_ascii=False, indent=2))
        return
    if args.command == "evaluate-extraction":
        if args.notice_file is not None:
            parser.error("evaluate-extraction 请使用 --dataset 指定数据集")
        if args.dataset is None:
            parser.error("evaluate-extraction 需要提供 --dataset 数据集 JSON")
        from app.services.extraction_evaluation import evaluate_extraction_file
        report = evaluate_extraction_file(args.dataset)
        text = json.dumps(report, ensure_ascii=False, indent=2)
        if args.output is not None:
            args.output.write_text(text + "\n", encoding="utf-8")
        print(text)
        return
    if args.dataset is not None or args.output is not None:
        parser.error("只有 evaluate-extraction 接收 --dataset 或 --output")
    if args.notice_file is not None:
        parser.error("只有 review-notice 接收公告文件")
    if args.command in {"migrate", "init-demo"}:
        root = Path(__file__).resolve().parents[1]
        config = Config(str(root / "alembic.ini"))
        config.set_main_option("script_location", str(root / "migrations"))
        config.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
        command.upgrade(config, "head")
        print("数据库迁移完成")
    if args.command in {"init-demo", "import-fixtures"}:
        from app.seed import seed_demo
        print(seed_demo())
    if args.command == "run-cycle":
        from app.worker import run_inline_cycle
        print(run_inline_cycle())
    if args.command == "worker":
        from app.worker import run_inline_cycle
        print("本地单进程提醒 Worker 已启动，间隔30秒。Ctrl+C退出。")
        try:
            while True:
                print(run_inline_cycle(), flush=True)
                time.sleep(30)
        except KeyboardInterrupt:
            print("Worker已停止")


if __name__ == "__main__":
    main()
