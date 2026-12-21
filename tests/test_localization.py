import unittest

from app.i18n import TRANSLATIONS, error_message, format_file_size, translate
from shared.locales import LANGUAGE_NAMES


class LocalizationTests(unittest.TestCase):
    def test_seven_languages_are_available(self):
        self.assertEqual(set(LANGUAGE_NAMES), {"en", "zh-CN", "zh-HK", "es", "fr", "ar", "ru"})

    def test_core_ui_labels_exist_in_each_language(self):
        for locale in LANGUAGE_NAMES:
            with self.subTest(locale=locale):
                self.assertNotEqual(translate(locale, "title"), "title")
                self.assertNotEqual(translate(locale, "tab_qa"), "tab_qa")
                self.assertNotEqual(translate(locale, "upload_label"), "upload_label")
                self.assertNotEqual(translate(locale, "generate_summary"), "generate_summary")
                for key in (
                    "chat_history", "rename_chat", "save_rename", "delete_chat",
                    "stop_generation", "stopping_generation", "generation_stopped",
                    "generation_searching", "generation_streaming", "response_time",
                ):
                    self.assertNotEqual(translate(locale, key), key)

    def test_file_size_uses_bytes_kib_and_mib(self):
        for size, expected in (
            (0, "0 B"), (1, "1 B"), (1023, "1023 B"), (1024, "1.0 KiB"),
            (1923, "1.9 KiB"), (1024 ** 2, "1.0 MiB"), (25 * 1024 ** 2, "25.0 MiB"),
        ):
            with self.subTest(size=size):
                self.assertEqual(format_file_size(size), expected)

    def test_demo_text_and_file_units_in_each_language(self):
        for locale in LANGUAGE_NAMES:
            with self.subTest(locale=locale):
                for key in ("selected_file_size", "demo_pdf_summary", "demo_skipped_pages", "run_stop_demo", "stop_demo_status"):
                    self.assertIn(key, TRANSLATIONS[locale])
                message = translate(locale, "selected_file_size", size=format_file_size(1923))
                self.assertIn("1.9 KiB", message)
                self.assertNotRegex(message, "MiB|Mio|МиБ")
                self.assertIn(translate(locale, "stop_generation"), translate(locale, "stop_demo_status"))
                self.assertIn("15", translate(locale, "stop_demo_status"))
                summary = translate(locale, "demo_pdf_summary")
                self.assertTrue(summary.startswith("### "))
                if locale != "en":
                    self.assertNotIn("Offline demonstration", summary)
        self.assertIn("核对原文", translate("zh-CN", "demo_pdf_summary"))

    def test_error_messages_are_localized(self):
        for locale in LANGUAGE_NAMES:
            with self.subTest(locale=locale):
                self.assertNotEqual(error_message(locale, "PDF_INVALID"), "Something went wrong. Please try again.")


if __name__ == "__main__":
    unittest.main()
