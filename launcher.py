# -*- coding: utf-8 -*-
"""
游龙 Agent · 桌面启动器
启动 Flask 服务并自动打开浏览器（PyInstaller 打包入口）。
"""
import logging
import os
import socket
import sys
import threading
import webbrowser

# 确保打包环境下可导入项目模块
if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from config import APP_HOST, APP_PORT, DATA_DIR  # noqa: E402

# 日志
LOG_DIR = DATA_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOG_DIR / "app.log", encoding="utf-8"),
    ],
)
logger = logging.getLogger("launcher")


def port_in_use(port: int) -> bool:
    """检测端口是否被占用（已有实例在跑则直接打开浏览器）。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind((APP_HOST, port))
            return False
        except OSError:
            return True


def open_browser(url: str) -> None:
    webbrowser.open(url)
    logger.info("已在浏览器打开 %s", url)


def main() -> None:
    if port_in_use(APP_PORT):
        url = f"http://127.0.0.1:{APP_PORT}"
        logger.info("检测到服务已在 %s 运行，直接打开浏览器", url)
        open_browser(url)
        return

    from app import app
    url = f"http://127.0.0.1:{APP_PORT}"
    logger.info("游龙 Agent 启动中 → %s", url)
    threading.Timer(1.2, open_browser, args=(url,)).start()
    app.run(host=APP_HOST, port=APP_PORT, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
