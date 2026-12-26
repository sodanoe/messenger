"""Mention identity, privacy, read state and realtime payloads."""

import unittest


from app.repositories.chat.mention_repo import mention_names


class MentionParsing(unittest.TestCase):
    def test_tokens_code_urls_and_email(self):
        content = 'Hi @alice, @bob. @{John Doe} @Сергей! email alice@bob.example https://site/@skip `@code` ```\n@fenced\n``` @alice again'
        self.assertEqual(mention_names(content), {'alice', 'bob', 'John Doe', 'Сергей'})
        self.assertEqual(mention_names('link https://site.example/@alice and `@bob\n@yes'), {'yes'})
        self.assertEqual(mention_names('@a-b @john.doe @under_score'), {'a-b','john.doe','under_score'})

    def test_markup_links_images_and_literal_tags_do_not_ping(self):
        text = '**@yes** [@label](https://example.test/) [x](javascript:@target) ![@image](https://example.test/pixel) <a title="@tag"> www.example.test/?q=@url mailto:user@example.test?body=@mail `@code` `@unclosed'
        self.assertEqual(mention_names(text), {'yes'})
        self.assertEqual(mention_names('before @yes ```\n@ignored'), {'yes'})
