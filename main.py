from services.log_config import setup_logging

logger = setup_logging(__name__)


def main():
    logger.info("cocAgent 启动")


if __name__ == "__main__":
    main()
