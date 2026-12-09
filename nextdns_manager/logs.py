"""Logging setup: coloured console output and a plain text file per run."""
import logging
import os
import time

LOG_FORMAT = '%(asctime)s [%(levelname)s] %(message)s'
DATE_FORMAT = '%Y-%m-%d %H:%M:%S'

_installed_handlers = []


class MillisecondFormatter(logging.Formatter):
    """Adds milliseconds to the timestamp."""

    def formatTime(self, record, datefmt=None):
        created = self.converter(record.created)
        if datefmt:
            return time.strftime(datefmt, created) + f'.{record.msecs:03.0f}'
        return self.default_msec_format % (time.strftime(self.default_time_format, created), record.msecs)


class ColourFormatter(MillisecondFormatter):
    """Colours each line by level, for the console."""

    COLOURS = {
        'ERROR': '\033[91m',
        'WARNING': '\033[93m',
        'INFO': '\033[92m',
        'DEBUG': '\033[94m',
    }
    RESET = '\033[0m'

    def format(self, record):
        colour = self.COLOURS.get(record.levelname, self.RESET)
        return f'{colour}{super().format(record)}{self.RESET}'


def setup_logging(level=logging.INFO, log_dir=None):
    """
    Logs to the console and, when log_dir is given, to log_dir/nextdns-manager_<time>.log.

    Safe to call more than once: handlers installed by an earlier call are replaced.
    Returns the path of the log file, or None.
    """

    root = logging.getLogger()
    for handler in _installed_handlers:
        root.removeHandler(handler)
        handler.close()
    _installed_handlers.clear()

    console = logging.StreamHandler()
    console.setFormatter(ColourFormatter(LOG_FORMAT, DATE_FORMAT))
    handlers = [console]

    log_file = None
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)
        log_file = os.path.join(log_dir, f"nextdns-manager_{time.strftime('%Y%m%d-%H%M%S')}.log")
        file_handler = logging.FileHandler(log_file, encoding='utf-8')
        file_handler.setFormatter(MillisecondFormatter(LOG_FORMAT, DATE_FORMAT))
        handlers.append(file_handler)

    root.setLevel(level)
    for handler in handlers:
        root.addHandler(handler)
        _installed_handlers.append(handler)

    # requests/urllib3 log every connection at DEBUG; keep them quiet unless something goes wrong
    logging.getLogger('urllib3').setLevel(logging.WARNING)
    return log_file
