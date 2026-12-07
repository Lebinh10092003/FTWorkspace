import base64
import struct
import zlib

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.authtoken.models import Token

from .models import UserProfile, UserSignature

URL = "/api/auth/my-signature"


def make_png(width=10, height=5, pad=0):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    raw = b"".join(b"\x00" + b"\x00\x00\x00\xff" * width for _ in range(height))
    data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return data


def b64(data):
    return "data:image/png;base64," + base64.b64encode(data).decode()


class MySignatureTests(TestCase):
    def _token(self, email):
        user = get_user_model().objects.create_user(username=email, email=email, password="StrongPassword9921")
        UserProfile.objects.create(email=email, name=email.split("@")[0], role="EMPLOYEE")
        return Token.objects.create(user=user).key

    def setUp(self):
        self.a = {"HTTP_AUTHORIZATION": f"Bearer {self._token('a-sign@example.com')}"}
        self.b = {"HTTP_AUTHORIZATION": f"Bearer {self._token('b-sign@example.com')}"}

    def test_requires_login(self):
        self.assertIn(self.client.get(URL).status_code, (401, 403))

    def test_empty_then_save_then_read(self):
        self.assertFalse(self.client.get(URL, **self.a).json()["hasSignature"])
        png = make_png()
        res = self.client.put(URL, {"image": b64(png)}, content_type="application/json", **self.a)
        self.assertEqual(res.status_code, 200)
        got = self.client.get(URL, **self.a).json()
        self.assertTrue(got["hasSignature"])
        self.assertEqual(got["image"], b64(png))
        self.assertEqual(bytes(UserSignature.objects.get(user_id="a-sign@example.com").image_png), png)

    def test_other_user_cannot_read_or_delete(self):
        self.client.put(URL, {"image": b64(make_png())}, content_type="application/json", **self.a)
        self.assertFalse(self.client.get(URL, **self.b).json()["hasSignature"])
        self.client.delete(URL, **self.b)
        self.assertTrue(UserSignature.objects.filter(user_id="a-sign@example.com").exists())

    def test_replace_keeps_one_row(self):
        for w in (10, 20):
            self.client.put(URL, {"image": b64(make_png(w))}, content_type="application/json", **self.a)
        self.assertEqual(UserSignature.objects.count(), 1)

    def test_rejects_non_png(self):
        for bad in (b64(b"GIF89a" + b"\x00" * 50), "data:image/jpeg;base64," + base64.b64encode(make_png()).decode(),
                    "not base64!!", "", base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"x" * 40).decode()):
            res = self.client.put(URL, {"image": bad}, content_type="application/json", **self.a)
            self.assertEqual(res.status_code, 400, bad[:30])
        self.assertEqual(UserSignature.objects.count(), 0)

    def test_rejects_too_large_file_and_dimensions(self):
        big = make_png() + b"\x00" * (300 * 1024)
        self.assertEqual(self.client.put(URL, {"image": b64(big)}, content_type="application/json", **self.a).status_code, 400)
        huge = make_png(2001, 1)
        self.assertEqual(self.client.put(URL, {"image": b64(huge)}, content_type="application/json", **self.a).status_code, 400)

    def test_delete(self):
        self.client.put(URL, {"image": b64(make_png())}, content_type="application/json", **self.a)
        res = self.client.delete(URL, **self.a)
        self.assertEqual(res.status_code, 200)
        self.assertFalse(self.client.get(URL, **self.a).json()["hasSignature"])
        self.assertEqual(self.client.delete(URL, **self.a).status_code, 200)
