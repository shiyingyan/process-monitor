import logging
import os.path
from logging import StreamHandler
from logging.handlers import RotatingFileHandler

__log_level = logging.DEBUG


# 配置日志
def setup_logger():
    # Create logger
    logger = logging.getLogger('proc_monitor')
    logger.setLevel(__log_level)

    log_dir = 'logs'
    if not os.path.exists(log_dir):
        os.makedirs(log_dir)

    # Create rotating file handler
    log_file = os.path.join(log_dir, 'process_monitor.log')
    handler = RotatingFileHandler(
        log_file,
        maxBytes=10 * 1024 * 1024,  # 10 MB
        backupCount=50,  # Keep 50 backup files
        encoding='utf-8'
    )
    handler.setLevel(__log_level)

    # Create formatter and add to handler
    formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    handler.setFormatter(formatter)

    # Add handler to logger
    logger.addHandler(StreamHandler())
    logger.addHandler(handler)

    return logger


# 获取logger实例
logger = setup_logger()
