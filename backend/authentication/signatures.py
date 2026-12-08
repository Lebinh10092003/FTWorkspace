"""Personal signature image: validation and API (owner-only)."""
import base64
import binascii
import struct

from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from .models import UserSignature
from .permissions import IsWorkspaceAuthenticated

MAX_SIGNATURE_BYTES = 300 * 1024
MAX_SIGNATURE_SIDE = 2000
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


class SignatureError(ValueError):
    pass


def decode_signature_png(value) -> bytes:
    text = str(value or "").strip()
    if text.startswith("data:"):
        header, _, text = text.partition(",")
        if not header.lower().startswith("data:image/png") or "base64" not in header.lower():
            raise SignatureError("Chữ ký phải là ảnh PNG.")
    if not text:
        raise SignatureError("Chưa có ảnh chữ ký.")
    if len(text) > MAX_SIGNATURE_BYTES * 4 // 3 + 16:
        raise SignatureError("Ảnh chữ ký tối đa 300 KB.")
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise SignatureError("Ảnh chữ ký không hợp lệ.")
    if len(data) > MAX_SIGNATURE_BYTES:
        raise SignatureError("Ảnh chữ ký tối đa 300 KB.")
    # Signature: 8-byte magic, then IHDR chunk (length 13, type, width, height).
    if len(data) < 33 or data[:8] != PNG_MAGIC or data[12:16] != b"IHDR":
        raise SignatureError("Chữ ký phải là ảnh PNG hợp lệ.")
    width, height = struct.unpack(">II", data[16:24])
    if not (0 < width <= MAX_SIGNATURE_SIDE and 0 < height <= MAX_SIGNATURE_SIDE):
        raise SignatureError(f"Kích thước ảnh chữ ký tối đa {MAX_SIGNATURE_SIDE}x{MAX_SIGNATURE_SIDE} điểm ảnh.")
    if not data.rstrip(b"\x00").endswith(b"IEND\xaeB`\x82"):
        raise SignatureError("Chữ ký phải là ảnh PNG hợp lệ.")
    return data


def _payload(sig):
    if not sig:
        return {"hasSignature": False, "image": "", "updatedAt": None, "fullName": ""}
    return {
        "hasSignature": True,
        "image": "data:image/png;base64," + base64.b64encode(bytes(sig.image_png)).decode("ascii"),
        "updatedAt": sig.updated_at.isoformat(),
        "fullName": sig.full_name or "",
    }


@api_view(["GET", "PUT", "DELETE"])
@permission_classes([IsWorkspaceAuthenticated])
def my_signature(request):
    """Only the signed-in user's own signature is ever read or written."""
    profile = request.user
    sig = UserSignature.objects.filter(user_id=profile.email).first()
    if request.method == "GET":
        return Response(_payload(sig))
    if request.method == "DELETE":
        if sig:
            sig.delete()
        return Response(_payload(None))
    try:
        data = decode_signature_png(request.data.get("image"))
    except SignatureError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    full_name = " ".join(str(request.data.get("fullName") or "").split())[:120]
    sig, _ = UserSignature.objects.update_or_create(
        user_id=profile.email, defaults={"image_png": data, "full_name": full_name})
    return Response(_payload(sig))
