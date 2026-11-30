from django.urls import path

from audit.app_views.audit_correction import audit_correction, audit_accept, audit_reject
from audit.app_views.audit_accuracy import audit_accuracy
from audit.app_views.audit_result import (
    audit_result,
    audit_result_error,
    audit_result_correct,
    audit_result_batch,
    audit_result_submit,
)

urlpatterns = [
    path("audit_result/<int:plan_id>", audit_result, name="audit_result"),
    path("audit_result_error/<int:item_id>", audit_result_error, name="audit_result_error"),
    path("audit_result_correct/<int:item_id>", audit_result_correct, name="audit_result_correct"),
    path("audit_result_batch/<int:plan_id>", audit_result_batch, name="audit_result_batch"),
    path("audit_result_submit/<int:plan_id>", audit_result_submit, name="audit_result_submit"),
]

urlpatterns += [
    path("audit_correction", audit_correction, name="audit_correction"),
    path("audit_accept/<int:correction_id>", audit_accept, name="audit_accept"),
    path("audit_reject/<int:correction_id>", audit_reject, name="audit_reject"),
]

urlpatterns += [
    path("audit_accuracy", audit_accuracy, name="audit_accuracy"),
]
