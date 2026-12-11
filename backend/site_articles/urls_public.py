from django.urls import path

from . import views

urlpatterns = [
    path("site-articles", views.public_feed, name="site-articles-public-feed"),
    path("site-articles/<slug:slug>", views.public_article, name="site-articles-public-detail"),
]
