import unittest

from soniox import Captions


def token(text, *, final=True, translated=False):
    return {
        "text": text,
        "is_final": final,
        "translation_status": "translation" if translated else "original",
    }


class SonioxCaptionTests(unittest.TestCase):
    def setUp(self):
        self.captions = Captions()

    def take(self, *tokens, finished=False):
        return list(self.captions.consume(tokens, finished=finished))

    def test_original_survives_an_endpoint_before_its_translation(self):
        self.assertEqual(self.take(token("First."), token("<end>")), [
            {"type": "partial", "text": "First."},
        ])
        self.assertEqual(self.take(token("Первое.", translated=True), token("<end>")), [
            {"type": "original", "id": 1, "text": "First."},
            {"type": "translation", "id": 1, "text": "Первое."},
            {"type": "partial", "text": ""},
        ])

    def test_draft_is_replaced_and_final_stream_flushes_without_an_endpoint(self):
        self.take(token("Test", final=False))
        self.assertEqual(self.take(token("Testing", final=False)), [
            {"type": "partial", "text": "Testing"},
        ])
        self.assertEqual(self.take(token("Testing."), token("Проверка.", translated=True), finished=True), [
            {"type": "original", "id": 1, "text": "Testing."},
            {"type": "translation", "id": 1, "text": "Проверка."},
            {"type": "partial", "text": ""},
        ])

    def test_missing_translation_does_not_drop_the_final_english(self):
        self.assertEqual(self.take(token("Keep this."), finished=True), [
            {"type": "original", "id": 1, "text": "Keep this."},
            {"type": "translation_error", "id": 1},
        ])
