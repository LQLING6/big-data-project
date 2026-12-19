"""重置课程演示数据库，方便课堂现场重新演示“手动爬虫 -> 新赛事入库”。

用法：
    python reset_demo.py --yes
运行前请先停止正在启动的 Flask 进程。
"""
from __future__ import annotations

import argparse
from pathlib import Path

from config import Config

from campuscomp.db import resolve_config_path


def main() -> None:
    parser = argparse.ArgumentParser(description="重置赛知课程演示数据库")
    parser.add_argument("--yes", action="store_true", help="跳过确认")
    args = parser.parse_args()
    path = resolve_config_path(Config.DATABASE_PATH, Config.BASE_DIR)
    if not args.yes:
        answer = input(f"将删除数据库 {path}，确认继续？[y/N] ").strip().lower()
        if answer not in {"y", "yes"}:
            print("已取消。")
            return
    for candidate in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        if candidate.exists():
            candidate.unlink()
            print(f"已删除：{candidate}")
    print("完成。再次运行 python app.py 会自动建表并写入演示账号与赛事。")


if __name__ == "__main__":
    main()
