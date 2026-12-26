"""Mention identity, privacy, read state and realtime payloads."""

import unittest


from app.repositories.chat.mention_repo import mention_names, mention_token, parse_mentions


class MentionParsing(unittest.TestCase):
    def test_reserved_names_and_ignored_contexts(self):
        text = (
            'channel here @channelish @hereafter @here.example alice@channel @here@host '
            'alias$@here @channel+name @here/path @channel#fragment\n'
            'https://site.test/?to=@channel www.example.org/#@here mailto:@channel '
            '[@here](https://site) [see @channel][ref] `@here` ``@channel`` \\@here\n'
            '    @channel\n~~~py\n@here\n~~~\n```\n@channel\n```'
        )
        assert parse_mentions(text, group_chat=True) == ({'channelish', 'hereafter', 'here.example'}, set())
        assert parse_mentions('(@channel) @channel, @here! @{here} @Here', group_chat=True) == (
            {'here', 'Here'}, {'channel', 'here'},
        )
        assert parse_mentions('@channel @here', group_chat=False) == ({'channel', 'here'}, set())
        assert mention_token('here') == '@{here}'
        assert mention_token('channel') == '@{channel}'

    def test_tokens_code_urls_and_email(self):
        content = 'Hi @alice, @bob. @{John Doe} @Сергей! email alice@bob.example https://site/@skip `@code` ```\n@fenced\n``` @alice again'
        self.assertEqual(mention_names(content), {'alice', 'bob', 'John Doe', 'Сергей'})
        self.assertEqual(mention_names('link https://site.example/@alice and `@bob\n@yes'), {'yes'})
        self.assertEqual(mention_names('@a-b @john.doe @under_score'), {'a-b','john.doe','under_score'})

    def test_markup_links_images_and_literal_tags_do_not_ping(self):
        text = '**@yes** [@label](https://example.test/) [x](javascript:@target) ![@image](https://example.test/pixel) <a title="@tag"> www.example.test/?q=@url mailto:user@example.test?body=@mail `@code` `@unclosed'
        self.assertEqual(mention_names(text), {'yes'})
        self.assertEqual(mention_names('before @yes ```\n@ignored'), {'yes'})
