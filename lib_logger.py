'''
lib_logger
'''
import logging
import time


class MilliSecondFormatter(logging.Formatter):
    def formatTime(self, record, datefmt=None):
        ct = self.converter(record.created)
        if datefmt:
            s = time.strftime(datefmt, ct)
            s += f".{record.msecs:03.0f}"
        else:
            t = time.strftime(self.default_time_format, ct)
            s = self.default_msec_format % (t, record.msecs)
        return s


class ColoredFormatter(MilliSecondFormatter):
    COLORS = {
        'ERROR': '\033[91m',  # Red
        'WARNING': '\033[93m',  # Yellow
        'INFO': '\033[92m',  # Green
        'DEBUG': '\033[94m',  # Blue
        'RESET': '\033[0m'  # Reset to default color
    }

    def format(self, record):
        log_message = super().format(record)
        log_level_color = self.COLORS.get(record.levelname, self.COLORS['RESET'])
        return f"{log_level_color}{log_message}{self.COLORS['RESET']}"


LOG_FORMAT = "%(asctime)s - [%(levelname)s]  : :  %(message)s"
DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
_handlers = []


def setup_logger(level=logging.INFO, log_dir='.'):
    """
    Sets up console (coloured) and file (plain text) logging.
    Safe to call more than once: earlier handlers from this module are replaced, not duplicated.
    """
    import os

    logger = logging.getLogger()
    for handler in _handlers:
        logger.removeHandler(handler)
        handler.close()
    _handlers.clear()

    current_time = time.strftime("%Y%m%d-%H%M%S")
    log_filename = os.path.join(log_dir, f"nextdns-domain-manager_{current_time}.log")

    file_handler = logging.FileHandler(log_filename, encoding='utf-8')
    file_handler.setFormatter(MilliSecondFormatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT))

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(ColoredFormatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT))

    logger.setLevel(level)
    for handler in (file_handler, console_handler):
        logger.addHandler(handler)
        _handlers.append(handler)


def log_info(message):
    logging.info(message)


def log_error(message):
    logging.error(message)


def log_warning(message):
    logging.warning(message)


def log_debug(message):
    logging.debug(message)
