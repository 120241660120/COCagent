import logging
import os
import sys
from logging.handlers import RotatingFileHandler

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
LOG_FORMAT = "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s"
LOG_DATE_FORMAT = "%m-%d %H:%M:%S"

LOG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
# dirname函数可以健壮地上溯，join函数可以健壮地拼接
os.makedirs(LOG_DIR, exist_ok=True)
LOG_FILE = os.path.join(LOG_DIR, "app.log")


def setup_logging(name: str | None = None) -> logging.Logger:
    """配置并返回 logger。全项目统一调用此函数。"""
    logger = logging.getLogger(name or __name__)

    if not logger.handlers:
        # 控制台
        console = logging.StreamHandler(sys.stdout) # 打印
        console.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT))
        logger.addHandler(console)

        # 文件（滚动，单文件最大 5MB，保留 3 个备份）
        file_handler = RotatingFileHandler(
            LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(logging.Formatter(LOG_FORMAT, datefmt=LOG_DATE_FORMAT))
        logger.addHandler(file_handler)

    logger.setLevel(getattr(logging, LOG_LEVEL, logging.INFO))

    # 避免第三方库的 DEBUG 日志刷屏
    for lib in ("chromadb", "sentence_transformers", "httpx", "urllib3", "openai"):
        logging.getLogger(lib).setLevel(logging.WARNING)

    return logger
