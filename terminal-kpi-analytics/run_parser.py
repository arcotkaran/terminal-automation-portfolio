"""Build the dataset:  python run_parser.py [--logs FOLDER] [--db FILE]"""
import argparse
import logging
import os
import sys
from datetime import datetime

from kpi_core import config, pipeline


def main():
    cli = argparse.ArgumentParser(description="Parse terminal event logs into a DuckDB dataset")
    cli.add_argument("--logs", default=config.RAW_LOGS_DIR, help="folder with logs, searched recursively")
    cli.add_argument("--db", default=config.DB_FILE, help="dataset to (re)build")
    args = cli.parse_args()

    os.makedirs(config.RUN_LOGS_DIR, exist_ok=True)
    log_file = os.path.join(config.RUN_LOGS_DIR, f"parser_{datetime.now():%Y%m%d_%H%M%S}.txt")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(log_file, encoding="utf-8"), logging.StreamHandler()])
    try:
        stats = pipeline.run(args.logs, args.db)
    except FileNotFoundError as exc:
        sys.exit(f"{exc}\nCreate demo logs first:  python generate_logs.py")
    print(f"{stats['messages']:,} messages from {stats['files_parsed']} files -> {stats['moves']:,} moves, "
          f"{stats['train_visits']} trains, {stats['issues']} integrity issues in {stats['total_seconds']:.1f} s")
    print(f"Dataset: {os.path.abspath(args.db)}")


if __name__ == "__main__":
    main()
