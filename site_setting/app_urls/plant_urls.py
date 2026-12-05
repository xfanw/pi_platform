from site_setting.app_views.plant import (
    plant_setup,
    create_plant,
    update_plant,
    create_sap_location,
    update_sap_location,
)
from django.urls import path
from site_setting.app_views import sap_location_upload

urlpatterns = [
    path("plant", plant_setup, name="plant_setup"),
    path("create_plant", create_plant, name="create_plant"),
    path("update_plant", update_plant, name="update_plant"),
    path("create_sap_location", create_sap_location, name="create_sap_location"),
    path("update_sap_location/<slug:sap_loc_id>", update_sap_location, name="update_sap_location"),
    path("sap_location/template", sap_location_upload.sap_location_template_download, name="sap_location_template_download"),
    path("sap_location/upload", sap_location_upload.sap_location_file_upload, name="sap_location_file_upload"),
    path("sap_location/batch/<int:batch_id>", sap_location_upload.sap_location_batch, name="sap_location_batch"),
    path("sap_location/batch/<int:batch_id>/confirm", sap_location_upload.sap_location_batch_confirm, name="sap_location_batch_confirm"),
]
