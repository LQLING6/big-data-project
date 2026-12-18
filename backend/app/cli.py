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
        "command", choices=["migrate", "init-demo", "import-fixtures", "run-cycle", "worker", "review-notice", "stage-review", "source-readiness", "evaluate-extraction"],
    )
    parser.add_argument("notice_file", nargs="?", type=Path, help="review-notice 或 stage-review 接收的公告 JSON 文件")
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
    if args.command == "stage-review":
        if args.notice_file is None:
            parser.error("stage-review 需要提供通知 JSON 文件")
        from sqlalchemy import select
        from sqlalchemy.exc import OperationalError
        from urllib.parse import urlsplit
        from app.crawlers.normalized import NormalizedNotice
        from app.db import SessionLocal
        from app.models import Source
        from app.services.normalized_ingestion import ingest_normalized_notice
        from app.services.review_records import list_review_records
        try:
            notice = NormalizedNotice.model_validate_json(args.notice_file.read_text(encoding="utf-8-sig"))
            if notice.sample_type != "real":
                raise ValueError("stage-review 只接收 sample_type=real 的待审通知")
            host = urlsplit(notice.source_url).hostname
            if not host:
                raise ValueError("通知缺少有效来源域名")
            base_url = f"https://{host}"
            with SessionLocal.begin() as db:
                source = db.scalar(select(Source).where(Source.base_url == base_url))
                if source is None:
                    source = Source(
                        name=notice.organizer,
                        base_url=base_url,
                        is_demo=False,
                        network_enabled=False,
                        policy_status="pending",
                    )
                    db.add(source)
                    db.flush()
                elif source.is_demo:
                    raise ValueError("演示通知不能写入演示来源，请使用独立本地来源")
                result = ingest_normalized_notice(db, source, notice)
                review = next(
                    (
                        item for item in list_review_records(db, status="pending")
                        if item["competition_id"] == result.competition.id
                    ),
                    None,
                )
                if review is None:
                    raise ValueError("已入库但未找到待审记录")
                summary = {
                    "review_id": review["review_id"],
                    "status": review["status"],
                    "competition_id": result.competition.id,
                    "competition_review_status": result.competition.review_status,
                    "notice_version_id": result.notice_version_id,
                    "network_requests": 0,
                    "next_step": "以管理员登录后进入“通知审核”页面处理该记录",
                }
        except OperationalError as error:
            parser.error("数据库尚未初始化，请先运行 python -m app.cli init-demo 或 migrate")
        except (OSError, ValueError) as error:
            parser.error(str(error))
        print(json.dumps(summary, ensure_ascii=False, indent=2))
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
        parser.error("只有 review-notice 或 stage-review 接收公告文件")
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
