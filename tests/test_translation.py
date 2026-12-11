import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "overseas-feed"))
import translate_util as tr
from generate_feed import has_coverage


class TranslationTests(unittest.TestCase):
    @patch.object(tr, "_load_cache", return_value={})
    @patch.object(tr, "_mymemory", return_value="A faster compiler for Python")
    @patch.object(tr, "_google_gtx", return_value="更快的 Python 编译器")
    def test_echo_triggers_fallback(self, google, memory, load):
        source = "A faster compiler for Python"
        translator = tr.Translator(min_interval=0)
        self.assertEqual(translator.translate(source), "更快的 Python 编译器")
        self.assertEqual(translator.ok, 1)
        self.assertEqual(translator.translate(source), "更快的 Python 编译器")
        google.assert_called_once_with(source)

    @patch.object(tr, "_load_cache", return_value={})
    @patch.object(tr, "_mymemory", return_value="MYMEMORY WARNING: QUOTA EXCEEDED")
    @patch.object(tr, "_google_gtx", return_value=" A faster compiler ")
    def test_echo_is_not_saved(self, google, memory, load):
        source = "A faster compiler"
        translator = tr.Translator(min_interval=0)
        self.assertEqual(translator.translate(source), source)
        self.assertEqual(translator.fail, 1)
        self.assertEqual(translator.cache, {})

    def test_translation_validation_and_boundaries(self):
        self.assertTrue(tr.valid_translation("Python 3.14 released", "Python 3.14 已发布"))
        self.assertFalse(tr.valid_translation("hi", "你\x01好"))
        self.assertFalse(tr.valid_translation("hi", "您好，MYMEMORY WARNING"))
        self.assertTrue(has_coverage(0, 0, 80))
        self.assertTrue(has_coverage(4, 5, 80))
        self.assertFalse(has_coverage(3, 5, 80))


if __name__ == "__main__":
    unittest.main()
