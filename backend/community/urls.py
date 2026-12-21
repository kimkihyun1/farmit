from django.urls import path

from . import views

urlpatterns = [
    path('community/posts', views.posts, name='community-posts'),
    path('community/posts/<int:post_id>', views.post_detail, name='community-post'),
    path('community/posts/<int:post_id>/answer', views.post_answer, name='community-post-answer'),
    path('community/posts/<int:post_id>/comments', views.post_comments, name='community-post-comments'),
    path('community/comments/<int:comment_id>', views.comment_detail, name='community-comment'),
]
