import unittest

from engine import Sentences


class SentenceTests(unittest.TestCase):
    def test_stream_splits_complete_sentences_and_flushes_the_tail(self):
        sentences = Sentences()
        self.assertEqual(sentences.push("We can start."), [])
        self.assertEqual(sentences.push(" Are you ready?"), ["We can start.", "Are you ready?"])
        self.assertEqual(sentences.push(" Let's go", end=True), ["Let's go"])
        self.assertEqual(sentences.push("", end=True), [])

    def test_decimal_and_title_are_not_sentence_boundaries(self):
        sentences = Sentences()
        self.assertEqual(sentences.push("Ask Dr."), [])
        self.assertEqual(sentences.push(" Lee about 3."), [])
        self.assertEqual(sentences.push("14 miles. Next sentence"), ["Ask Dr. Lee about 3.14 miles."])

    def test_sentence_keeps_a_closing_quote(self):
        sentences = Sentences()
        self.assertEqual(sentences.push('She said, "Ready?" Then we left.'), ['She said, "Ready?"'])
        self.assertEqual(sentences.push("", end=True), ["Then we left."])
