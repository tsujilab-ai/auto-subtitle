import contextlib
import io
import unittest

from auto_subtitle import describe
from auto_subtitle.__main__ import main


class SmokeTest(unittest.TestCase):
    def test_describe_names_the_repo(self):
        self.assertTrue(describe().startswith("auto-subtitle"))

    def test_main_without_command_shows_help(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main([]), 0)
        self.assertIn("auto-subtitle", out.getvalue())
        self.assertIn("build", out.getvalue())


if __name__ == "__main__":
    unittest.main()
