"""Mention identity, privacy, read state and realtime payloads."""

import unittest


from app.repositories.chat.mention_repo import mention_names


class MentionParsing(unittest.TestCase):
    def test_tokens_code_urls_and_email(self):
        content = 'Hi @alice, @bob. @{John Doe} @Сергей! email alice@bob.example https://site/@skip `@code` ```\n@fenced\n``` @alice again'
        self.assertEqual(mention_names(content), {'alice', 'bob', 'John Doe', 'Сергей'})
        self.assertEqual(mention_names('link https://site.example/@alice and `@bob\n@yes'), {'yes'})
        self.assertEqual(mention_names('@a-b @john.doe @under_score'), {'a-b','john.doe','under_score'})
