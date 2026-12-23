from django.urls import path

from . import views

# Nằm dưới /api/examination để dùng chung quyền của mô-đun Khảo thí (authentication/permissions.py).
urlpatterns = [
    path('examination/khaothi-report', views.overview),
    path('examination/khaothi-report/seasons/<int:season_id>', views.season),
    path('examination/khaothi-report/refresh', views.refresh),
    path('examination/khaothi-report/connection', views.connection),
]
