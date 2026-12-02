from django.urls import path

from audit.app_views.audit_plan_detail import audit_candidate_detail, audit_candidate_update, audit_plan_detail, audit_plan_regenerate
from audit.app_views.audit_plan import audit_plan_finalize, audit_planning, audit_planning_create, audit_workbook

urlpatterns = [
    path("audit_planning", audit_planning, name="audit_planning"),
    path("audit_planning_create", audit_planning_create, name="audit_planning_create"),
    path("audit_plan_finalize/<int:plan_id>", audit_plan_finalize, name="audit_plan_finalize"),
    path("audit_workbook/<int:plan_id>", audit_workbook, name="audit_workbook"),
]

urlpatterns += [
    path("audit_plan_detail/<int:plan_id>", audit_plan_detail, name="audit_plan_detail"),
    path("audit_plan_regenerate/<int:plan_id>", audit_plan_regenerate, name="audit_plan_regenerate"),
    path("audit_candidate_detail/<int:candidate_id>", audit_candidate_detail, name="audit_candidate_detail"),
    path("audit_candidate_update/<int:candidate_id>", audit_candidate_update, name="audit_candidate_update"),
]
