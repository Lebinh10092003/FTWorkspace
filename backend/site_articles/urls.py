from django.urls import path

from . import views

urlpatterns = [
    path("articles/", views.articles_list_create, name="site-articles"),
    path("articles/<int:pk>/", views.article_detail, name="site-article-detail"),
    path("articles/<int:pk>/publish/", views.article_publish, name="site-article-publish"),
    path("articles/<int:pk>/unpublish/", views.article_unpublish, name="site-article-unpublish"),
    path("articles/<int:pk>/preview/", views.article_preview, name="site-article-preview"),
    path("articles/<int:pk>/attachments/", views.article_attachment_upload, name="site-article-attachment-upload"),
    path("articles/<int:pk>/attachments/<int:att_id>/", views.article_attachment_delete, name="site-article-attachment-delete"),
    path("articles/sanitize/", views.sanitize_preview, name="site-article-sanitize"),
    path("articles/upload-image/", views.article_upload_image, name="site-article-upload"),
]

public_urlpatterns = [
    path("site-articles", views.public_feed, name="site-articles-public-feed"),
    path("site-articles/<slug:slug>", views.public_article, name="site-articles-public-detail"),
    path("site-attachments/<int:att_id>/", views.public_attachment, name="site-articles-public-file"),
]
