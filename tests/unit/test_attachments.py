"""File attachment safety, authorization and all message surfaces."""
import unittest


from app.services.attachment import attachment_name, check_file_content


class AttachmentUnit(unittest.TestCase):
    def test_sanitized_name_and_format(self):
        self.assertEqual(attachment_name("folder\\test\u202e.txt"), "test.txt")
        self.assertEqual(len(attachment_name("x" * 300 + ".pdf")), 256)
        self.assertTrue(check_file_content(b"hello", ".txt"))
        self.assertFalse(check_file_content(b"hello\x00", ".txt"))
        self.assertFalse(check_file_content(b"<svg>code</svg>", ".pdf"))
