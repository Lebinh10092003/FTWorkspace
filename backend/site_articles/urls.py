from django.urls import path

from . import views

urlpatterns = [
    path("articles/", views.articles_list_create, name="site-articles"),
    path("articles/<int:pk>/", views.article_detail, name="site-article-detail"),
    path("articles/<int:pk>/publish/", views.article_publish, name="site-article-publish"),
    path("articles/<int:pk>/unpublish/", views.article_unpublish, name="site-article-unpublish"),
    path("articles/<int:pk>/preview/", views.article_preview, name="site-article-preview"),
    path("articles/upload-image/", views.article_upload_image, name="site-article-upload"),
]

public_urlpatterns = [
    path("site-articles", views.public_feed, name="site-articles-public-feed"),
    path("site-articles/<slug:slug>", views.public_article, name="site-articles-public-detail"),
]
