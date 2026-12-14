import logging
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import lib_logger  # noqa: E402


def record(level=logging.INFO, msg='hello'):
    r = logging.LogRecord('t', level, __file__, 1, msg, None, None)
    r.created = 0
    r.msecs = 7
    return r


class FormatterTest(unittest.TestCase):
    def test_milliseconds_with_datefmt(self):
        f = lib_logger.MilliSecondFormatter(datefmt='%Y')
        self.assertTrue(f.formatTime(record(), '%Y').endswith('.007'))

    def test_milliseconds_default_format(self):
        f = lib_logger.MilliSecondFormatter()
        self.assertTrue(f.formatTime(record()).endswith(',007'))

    def test_colors_by_level(self):
        f = lib_logger.ColoredFormatter(fmt='%(message)s')
        self.assertEqual(f.format(record(logging.ERROR)), '\033[91mhello\033[0m')
        self.assertEqual(f.format(record(logging.CRITICAL)), '\033[0mhello\033[0m')


class SetupLoggerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = logging.getLogger()
        self.saved_level = self.root.level
        logging.disable(logging.NOTSET)

    def tearDown(self):
        for h in list(lib_logger._handlers):
            self.root.removeHandler(h)
            h.close()
        lib_logger._handlers.clear()
        self.root.setLevel(self.saved_level)
        logging.disable(logging.CRITICAL)
        self.tmp.cleanup()

    def test_no_duplicate_handlers_and_plain_file(self):
        before = len(self.root.handlers)
        lib_logger.setup_logger(logging.DEBUG, log_dir=self.tmp.name)
        lib_logger.setup_logger(logging.INFO, log_dir=self.tmp.name)
        self.assertEqual(len(self.root.handlers), before + 2)
        self.assertEqual(self.root.level, logging.INFO)

        file_handler = next(h for h in lib_logger._handlers if isinstance(h, logging.FileHandler))
        console = next(h for h in lib_logger._handlers if not isinstance(h, logging.FileHandler))
        console.setStream(open(os.devnull, 'w'))
        self.addCleanup(console.stream.close)

        lib_logger.log_info('info-msg')
        lib_logger.log_warning('warn-msg')
        lib_logger.log_error('error-msg')
        lib_logger.log_debug('debug-msg')  # below INFO, not written
        file_handler.flush()

        with open(file_handler.baseFilename, encoding='utf-8') as f:
            text = f.read()
        self.assertIn('[INFO]', text)
        self.assertIn('warn-msg', text)
        self.assertIn('error-msg', text)
        self.assertNotIn('debug-msg', text)
        self.assertNotIn('\033[', text)


if __name__ == '__main__':
    unittest.main()
