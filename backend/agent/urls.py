from django.urls import path

from . import views

urlpatterns = [
    path('farms', views.farms, name='farms'),
    path('farms/<int:farm_id>', views.farm_detail, name='farm-detail'),
    path('farms/<int:farm_id>/roadmap', views.farm_roadmap, name='farm-roadmap'),
    path('farms/<int:farm_id>/log', views.farm_log, name='farm-log'),
    path('farms/<int:farm_id>/plan', views.farm_plan, name='farm-plan'),
    path('farms/<int:farm_id>/brief', views.farm_brief, name='farm-brief'),
    path('briefs/today', views.briefs_today, name='briefs-today'),
    path('todos/<int:todo_id>', views.todo_detail, name='todo-detail'),
    path('todos/<int:todo_id>/explain', views.todo_explain, name='todo-explain'),
]
