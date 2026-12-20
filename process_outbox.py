"""命令行邮件 Outbox worker。

用法：
    python process_outbox.py
    python process_outbox.py --limit 20

可以放入 Windows 任务计划或 cron；单进程演示也可以由管理员后台按钮触发。
"""
from __future__ import annotations

import argparse
from contextlib import closing

from campuscomp import create_app
from campuscomp.db import connect_db, database_path
from campuscomp.services.outbox import process_outbox


def main() -> int:
    parser = argparse.ArgumentParser(description="处理 CampusComp 邮件 Outbox")
    parser.add_argument("--limit", type=int, default=None, help="本次最多处理多少封")
    args = parser.parse_args()

    app = create_app()
    with closing(connect_db(database_path(app.config), autocommit=True)) as connection:
        result = process_outbox(connection, app.config, limit=args.limit)
    print(
        f"provider={result['provider']} processed={result['processed']} "
        f"sent={result['sent']} retried={result['retried']} failed={result['failed']}"
    )
    if result.get("skipped_reason"):
        print(f"skipped: {result['skipped_reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
