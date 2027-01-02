"""What is kept as a picture is one, whatever the site says of it: it is shown at our own address."""

import base64
import unittest
from unittest import mock

from core.api.nodes import picture
from core.api.request.refusal import Refusal

PNG = b"\x89PNG\r\n\x1a\n rest"


class Picture(unittest.TestCase):
    def read(self, content, status=200):
        with mock.patch.object(picture, "get_public", return_value=(status, content)), mock.patch.object(picture.settings, "value_of", return_value=100):
            return picture.read_from("https://pictures.example/a")

    def test_its_own_first_bytes_say_what_it_is(self):
        for content, type in ((PNG, "image/png"), (b"\xff\xd8\xff\xe0", "image/jpeg"), (b"GIF89a", "image/gif"), (b"RIFF\x01\x02\x03\x04WEBP", "image/webp")):
            kept = self.read(content)
            self.assertEqual((kept["content_type"], base64.b64decode(kept["content"])), (type, content))

    def test_anything_else_is_not_kept(self):
        for content in (b"", b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"<!doctype html>", b"RIFF\x01\x02\x03\x04WAVE", b" " + PNG):
            self.assertRaises(Refusal, self.read, content)
        self.assertRaises(Refusal, self.read, PNG, 404)


if __name__ == "__main__": unittest.main()
