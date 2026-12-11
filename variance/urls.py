from django.urls import path
from variance.app_views.capture import capture_compare, capture_detail, capture_download, capture_view, capture_create, capture_retry
from variance.app_views.by_sap_location import generate_recount_sheet, variance_by_sap_location
from variance.app_views.by_location import variance_by_location

from variance.app_views.post_batches import post_batches_view, post_batch_detail, post_batch_confirm
from variance.app_views.live_report import post_batch_create, variance_export
from variance.app_views.by_part import add_comment, add_decision, variance_by_part
from variance.app_views.live_report import add_live_comment, get_comment
from variance.app_views.live_report import variance_live_report

app_name = "variance"

urlpatterns = [
    path("variance_by_part", variance_by_part, name="variance_by_part"),
    path("add_comment", add_comment, name="add_comment"),
    path("add_decision", add_decision, name="add_decision"),
]

urlpatterns += [
    path("variance_by_location", variance_by_location, name="variance_by_location"),  # removed 12.01 see comments in by_location.py
    path("variance_by_sap_location", variance_by_sap_location, name="variance_by_sap_location"),
    path("generate_recount_sheet/<int:variance_id>", generate_recount_sheet, name="generate_recount_sheet"),
]

urlpatterns += [
    path("variance_live_report", variance_live_report, name="variance_live_report"),
    path("get_comment", get_comment, name="get_comment"),
    path("add_live_comment", add_live_comment, name="add_live_comment"),
    path("post_batch_create", post_batch_create, name="post_batch_create"),
    path("variance_export", variance_export, name="variance_export"),
]
urlpatterns += [
    path("post_batches", post_batches_view, name="post_batches"),
    path("post_batches/<int:batch_id>", post_batch_detail, name="post_batches_detail"),
    path("post_batches/<int:batch_id>/confirm", post_batch_confirm, name="post_batches_confirm"),
]

urlpatterns += [
    path("capture_view", capture_view, name="capture_view"),
    path("capture/create", capture_create, name="capture_create"),
    path("capture/<int:capture_id>/retry", capture_retry, name="capture_retry"),
    path("capture_detail/<int:capture_id>", capture_detail, name="capture_detail"),
    path("capture_download/<int:capture_id>", capture_download, name="capture_download"),
    path("capture_compare", capture_compare, name="capture_compare"),
]
