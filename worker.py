# -*- coding: utf-8 -*-
"""独立扫描 Worker 进程 — 扫描/调度与 web 进程解耦的运行入口。

为什么解耦：
web 进程（gunicorn 32 线程）同时承载 HTTP 请求与信号扫描/机会榜预热/
momentum 同步。扫描是重 IO（几十只标的外部行情请求），用户量上来后
会与页面请求互相争抢线程与外部接口配额。独立 worker 进程把这条
后台流水线从请求路径剥离。

用法（两种部署形态，可共存）：
  1) 单进程模式（默认）：不启动本文件，SCHEDULER_IN_WEB=true，web 自带调度。
  2) 独立 worker 模式：
       # web 进程
       SCHEDULER_IN_WEB=false gunicorn ... app:app
       # worker 进程（另开一个终端 / 容器）
       python worker.py

安全性：
- 调度器内部已有跨进程文件锁（data/scheduler.lock）：即使 web 与 worker
  两边都配置成可扫描，同一时刻也只有一个进程真正执行扫描；
- worker 不监听任何端口，不加载 Flask 路由，攻击面不扩大；
- MySQL 不可用时自动回退文件存储（与 web 进程同一套逻辑）。
"""
from __future__ import annotations

import logging
import signal
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import config  # noqa: E402  触发 .env 加载

from services.scheduler import start_scheduler  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
)
logger = logging.getLogger("worker")

_stop = False


def _handle(sig, frame):
    global _stop
    _stop = True
    logger.info("收到 %s，worker 将在当前循环结束后退出", sig)


def main() -> int:
    logger.info("=" * 60)
    logger.info("游龙 Agent 扫描 Worker 启动（独立进程模式）")
    logger.info("数据目录: %s", config.DATA_DIR)
    logger.info("提示: web 进程建议配置 SCHEDULER_IN_WEB=false 避免重复扫描")
    logger.info("=" * 60)

    signal.signal(signal.SIGINT, _handle)
    signal.signal(signal.SIGTERM, _handle)

    try:
        start_scheduler()
    except Exception as e:
        logger.error("调度器启动失败: %s", e)
        return 1

    logger.info("调度器已接管本进程，主线程进入等待（Ctrl+C 退出）")
    try:
        while not _stop:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    logger.info("Worker 已退出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
