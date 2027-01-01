from django.urls import path
from .views import training_create, training_download, training_preview, training_video, training_view

app_name = "training"

urlpatterns = [
    path("", training_view, name="training_view"),
    path("create/", training_create, name="training_create"),
    path("<int:training_id>/download/", training_download, name="training_download"),
    path("<int:training_id>/preview/", training_preview, name="training_preview"),
    path("<int:training_id>/video/", training_video, name="training_video"),
]
