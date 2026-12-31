from django.urls import path

from . import views

urlpatterns = [
    path("jobs/", views.video_jobs, name="video_jobs"),
    path("jobs/<int:pk>/", views.video_job_detail, name="video_job_detail"),
    path("jobs/<int:pk>/stream/", views.video_job_stream, name="video_job_stream"),
    path("jobs/<int:pk>/download/", views.video_job_download, name="video_job_download"),
    path("jobs/<int:pk>/approve/", views.video_job_approve, name="video_job_approve"),
    path("jobs/<int:pk>/reject/", views.video_job_reject, name="video_job_reject"),
    path("jobs/<int:pk>/rerender/", views.video_job_rerender, name="video_job_rerender"),
]
