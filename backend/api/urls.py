from django.urls import path

from . import ops, views

urlpatterns = [
    path('health', views.health, name='health'),
    path('map-config', views.map_config, name='map-config'),
    path('search', views.search, name='search'),
    path('ops/collect-status', ops.collect_status, name='ops-collect-status'),
]
