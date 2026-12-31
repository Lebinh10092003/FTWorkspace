"""API hàng chờ video: tạo phiếu, danh sách, chi tiết, xem/tải MP4, duyệt/từ chối/dựng lại.

Quyền: người dùng đã đăng nhập và có quyền mô-đun Truyền thông (social-dashboard)
hoặc ADMIN — giống các API trợ lý của app publishing. Không trả kịch bản JSON ra API.
"""

from __future__ import annotations

import json

from typing import Tuple

from django.http import FileResponse, HttpResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from authentication.permissions import IsWorkspaceAuthenticated

from .models import VideoJob
from .script import ScriptError, VideoScript
from .serializers import serialize_video_job
from .storage import VideoPathError, delete_video_file, resolve_video_path, video_output_dir

STREAM_CHUNK_SIZE = 64 * 1024


def _request_role(request) -> str:
    return str(
        getattr(request, "user_role", "")
        or getattr(getattr(request, "user", None), "role", "")
        or ""
    ).upper()


def _can_use_communication(request) -> bool:
    """Cùng quyền với module Truyền thông / trợ lý publishing."""
    if _request_role(request) == "ADMIN":
        return True
    modules = getattr(request, "access_modules", None)
    if modules is None:
        modules = getattr(getattr(request, "user", None), "access_modules", []) or []
    return "social-dashboard" in set(modules or [])


def _forbidden():
    return Response(
        {"error": "Chỉ người có quyền Truyền thông mới được dùng hàng chờ video."},
        status=status.HTTP_403_FORBIDDEN,
    )


def _validate_script_payload(payload: dict) -> Tuple[dict, str]:
    """Đọc kịch bản từ payload (dict hoặc chuỗi JSON) và kiểm tra bằng VideoScript."""
    raw_script = payload.get("script")
    if raw_script is None:
        raw_script = payload.get("scriptJson") or payload.get("script_json")
    if isinstance(raw_script, str):
        try:
            raw_script = json.loads(raw_script)
        except json.JSONDecodeError as exc:
            raise ScriptError(f"Kịch bản JSON lỗi cú pháp: {exc.msg}") from exc
    if not isinstance(raw_script, dict) or not raw_script:
        raise ScriptError("Vui lòng gửi kịch bản video dạng JSON.")
    # Kiểm tra cấu trúc + chặn đường dẫn ảnh/nhạc/logo ngoài thư mục cho phép.
    VideoScript.from_dict(raw_script, base_dir=str(video_output_dir()))
    title = str(payload.get("title") or raw_script.get("title") or "").strip()
    if not title:
        title = "Video"
    return raw_script, title[:255]


@api_view(["GET", "POST"])
@permission_classes([IsWorkspaceAuthenticated])
def video_jobs(request):
    if not _can_use_communication(request):
        return _forbidden()
    if request.method == "GET":
        qs = VideoJob.objects.select_related("created_by", "reviewed_by")
        status_filter = str(request.query_params.get("status") or "").strip()
        if status_filter:
            qs = qs.filter(status=status_filter)
        limit_raw = request.query_params.get("limit")
        try:
            limit = min(max(int(limit_raw or 100), 1), 200)
        except (TypeError, ValueError):
            limit = 100
        jobs = list(qs[:limit])
        return Response([serialize_video_job(job) for job in jobs])

    payload = request.data if isinstance(request.data, dict) else {}
    try:
        script, title = _validate_script_payload(payload)
    except (ScriptError, VideoPathError) as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    job = VideoJob.objects.create(
        title=title,
        created_by=request.user,
        source=VideoJob.SOURCE_MANUAL,
        script=script,
        status=VideoJob.STATUS_QUEUED,
        progress=0,
    )
    return Response(serialize_video_job(job), status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def video_job_detail(request, pk: int):
    if not _can_use_communication(request):
        return _forbidden()
    job = get_object_or_404(VideoJob.objects.select_related("created_by", "reviewed_by"), pk=pk)
    return Response(serialize_video_job(job))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def video_job_approve(request, pk: int):
    if not _can_use_communication(request):
        return _forbidden()
    job = get_object_or_404(VideoJob, pk=pk)
    if job.status != VideoJob.STATUS_DONE:
        return Response(
            {"error": "Chỉ duyệt được video đã dựng xong."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    now = timezone.now()
    job.status = VideoJob.STATUS_APPROVED
    job.reviewed_by = request.user
    job.reviewed_at = now
    job.updated_at = now
    job.save(update_fields=["status", "reviewed_by", "reviewed_at", "updated_at"])
    return Response(serialize_video_job(job))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def video_job_reject(request, pk: int):
    if not _can_use_communication(request):
        return _forbidden()
    job = get_object_or_404(VideoJob, pk=pk)
    if job.status != VideoJob.STATUS_DONE:
        return Response(
            {"error": "Chỉ từ chối được video đã dựng xong."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    now = timezone.now()
    job.status = VideoJob.STATUS_REJECTED
    job.reviewed_by = request.user
    job.reviewed_at = now
    job.updated_at = now
    job.save(update_fields=["status", "reviewed_by", "reviewed_at", "updated_at"])
    return Response(serialize_video_job(job))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def video_job_rerender(request, pk: int):
    if not _can_use_communication(request):
        return _forbidden()
    job = get_object_or_404(VideoJob, pk=pk)
    if job.status == VideoJob.STATUS_RENDERING:
        return Response(
            {"error": "Video đang được dựng, chưa thể dựng lại."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if job.status == VideoJob.STATUS_QUEUED:
        return Response(
            {"error": "Video này đang chờ dựng, chưa cần dựng lại."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    delete_video_file(job.output_path)
    now = timezone.now()
    job.status = VideoJob.STATUS_QUEUED
    job.progress = 0
    job.output_path = ""
    job.error_message = ""
    job.started_at = None
    job.finished_at = None
    job.reviewed_by = None
    job.reviewed_at = None
    job.updated_at = now
    job.save(
        update_fields=[
            "status",
            "progress",
            "output_path",
            "error_message",
            "started_at",
            "finished_at",
            "reviewed_by",
            "reviewed_at",
            "updated_at",
        ]
    )
    return Response(serialize_video_job(job))


def _parse_range_header(header: str, size: int) -> Tuple[int, int]:
    """Đọc một dải `bytes=start-end`; lỗi thì raise ValueError."""
    value = str(header or "").strip()
    if not value.lower().startswith("bytes="):
        raise ValueError("Range không hợp lệ.")
    spec = value[6:].split(",", 1)[0].strip()
    if "-" not in spec or size <= 0:
        raise ValueError("Range không hợp lệ.")
    start_text, end_text = spec.split("-", 1)
    try:
        if start_text == "":
            suffix = int(end_text)
            if suffix <= 0:
                raise ValueError("Range không hợp lệ.")
            start = max(0, size - suffix)
            end = size - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text != "" else size - 1
    except ValueError as exc:
        raise ValueError("Range không hợp lệ.") from exc
    if start < 0 or start >= size or end < start:
        raise ValueError("Range không hợp lệ.")
    return start, min(end, size - 1)


def _range_not_satisfiable(size: int) -> HttpResponse:
    response = HttpResponse(status=416)
    response["Content-Range"] = f"bytes */{size}"
    response["Accept-Ranges"] = "bytes"
    return response


def _serve_video_file(request, job: VideoJob, *, as_attachment: bool):
    if not job.output_path:
        return Response(
            {"error": "Chưa có tệp video cho phiếu này."},
            status=status.HTTP_404_NOT_FOUND,
        )
    try:
        path = resolve_video_path(job.output_path)
    except VideoPathError:
        return Response(
            {"error": "Đường dẫn video không hợp lệ."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if not path.is_file():
        return Response(
            {"error": "Chưa có tệp video cho phiếu này."},
            status=status.HTTP_404_NOT_FOUND,
        )
    size = path.stat().st_size
    range_header = request.headers.get("Range") or request.META.get("HTTP_RANGE")
    if range_header:
        try:
            start, end = _parse_range_header(range_header, size)
        except ValueError:
            return _range_not_satisfiable(size)
        length = end - start + 1

        def stream_file():
            with open(path, "rb") as handle:
                handle.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = handle.read(min(STREAM_CHUNK_SIZE, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        response = StreamingHttpResponse(stream_file(), status=206, content_type="video/mp4")
        response["Content-Range"] = f"bytes {start}-{end}/{size}"
        response["Content-Length"] = str(length)
    else:
        response = FileResponse(
            open(path, "rb"),
            content_type="video/mp4",
            as_attachment=as_attachment,
            filename=f"video-{job.pk}.mp4",
        )
        response["Content-Length"] = str(size)
    response["Accept-Ranges"] = "bytes"
    return response


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def video_job_stream(request, pk: int):
    if not _can_use_communication(request):
        return _forbidden()
    job = get_object_or_404(VideoJob, pk=pk)
    return _serve_video_file(request, job, as_attachment=False)


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def video_job_download(request, pk: int):
    if not _can_use_communication(request):
        return _forbidden()
    job = get_object_or_404(VideoJob, pk=pk)
    return _serve_video_file(request, job, as_attachment=True)
