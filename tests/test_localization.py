import unittest

from app.i18n import translate, error_message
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

    def test_error_messages_are_localized(self):
        for locale in LANGUAGE_NAMES:
            with self.subTest(locale=locale):
                self.assertNotEqual(error_message(locale, "PDF_INVALID"), "Something went wrong. Please try again.")


if __name__ == "__main__":
    unittest.main()
