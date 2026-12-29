from urllib.parse import urlencode

from access_control.app_functions import is_global_manager, is_plant_manager, my_sap_loc
from core._imports_for_views import *
from core.app_functions import http_excel, get_paginated_obj
from core.context_processors import get_basic_info
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Subquery
from django.urls import reverse
from cycles.app_models.cycle_models import CycleSAPLocation
from cycles.models import PICycle
from variance.app_functions.report import get_live_var_context, get_part_sap_matrix
from variance.app_functions.excel_export import variance_export_excel_bytes
from variance.app_functions.variance import exclude_excluded_parts
from variance.models import CycleVariance, VarianceComment, PostBatch, PostBatchLine, VarianceResolution

PERMISSION = "Variance.Live Variance Report"


def _report_filters(data):
    return {
        "department": data.get("department", "").strip(),
        "sap_location": data.get("sap_location", "").strip().upper(),
        "business_unit": data.get("business_unit", "").strip(),
        "inventory_type": data.get("inventory_type", "").strip().upper(),
        "search": data.get("search", "").strip(),
        "show": data.get("show", ""),
    }


def _apply_report_filters(variances, filters):
    search = filters["search"]
    if search:
        variances = variances.filter(Q(part__part_number__icontains=search) | Q(part__description__icontains=search))
    for key, lookup in (
        ("department", "sap_department__icontains"),
        ("sap_location", "sap_code__icontains"),
        ("business_unit", "part__business_unit__icontains"),
    ):
        if filters[key]:
            variances = variances.filter(**{lookup: filters[key]})
    if filters["inventory_type"] == "FII_OWNED":
        variances = variances.filter(is_cs=False)
    elif filters["inventory_type"] == "CONSIGNED":
        variances = variances.filter(is_cs=True)
    elif filters["inventory_type"]:
        variances = variances.none()
    if filters["show"] != "all":
        variances = variances.exclude(variance_quantity=0)
    return variances


def _report_redirect(filters):
    return redirect(f"{reverse('variance:variance_live_report')}?{urlencode(filters)}")


def _allowed_sap_codes(user, plant):
    if is_global_manager(user) or is_plant_manager(user, plant):
        return None
    return my_sap_loc(user, plant)


def _apply_location_filters(locations, filters):
    if filters["department"]:
        locations = locations.filter(sap_location__department__icontains=filters["department"])
    if filters["sap_location"]:
        locations = locations.filter(sap_location__code__icontains=filters["sap_location"])
    return locations


def _report_locations(locations, variances, selected_type):
    def matching_locations(is_cs):
        codes = variances.filter(is_cs=is_cs).values("sap_code")
        return list(
            locations.filter(sap_location__code__in=codes)
            .values(code=F("sap_location__code"), department=F("sap_location__department"))
            .order_by("sap_location__department", "sap_location__code")
        )

    tk_locations = matching_locations(False) if selected_type != "CONSIGNED" else []
    cs_locations = matching_locations(True) if selected_type != "FII_OWNED" else []
    return tk_locations, cs_locations


@login_required
def variance_live_report(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view variance report. {msg}"))
        return redirect("core:home")

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        context["is_closed"] = True
        active_cycle = PICycle.objects.filter(plant=plant, status="CLOSED").order_by("-opened_at").first()
        if not active_cycle:
            return render(request, "variance/live_report.html", context)

    can_manage, msg = check_permission(curr_user, plant, PERMISSION, True)
    context["can_decide"] = can_manage

    # allowed_sap_codes = _allowed_sap_codes(curr_user, plant) # User can see all sap locations without the limit of their permissions
    cycle_locations = CycleSAPLocation.objects.filter(cycle=active_cycle, is_active=True)
    curr_var_set = exclude_excluded_parts(CycleVariance.objects.filter(cycle=active_cycle, plant=plant))
    context.update(get_live_var_context(curr_var_set))
    # if allowed_sap_codes is not None:
    #     cycle_locations = cycle_locations.filter(sap_location__code__in=allowed_sap_codes)
    #     curr_var_set = curr_var_set.filter(sap_location__code__in=allowed_sap_codes)

    cycle_sap_locations = list(
        cycle_locations.values(code=F("sap_location__code"), department=F("sap_location__department")).order_by(
            "sap_location__department", "sap_location__code"
        )
    )
    context["department_list"] = sorted(set({dept["department"] for dept in cycle_sap_locations}))
    context["sap_list"] = cycle_sap_locations
    context["bu_list"] = sorted(curr_var_set.values_list("part__business_unit", flat=True).distinct())

    filters = _report_filters(request.GET)
    selected_department = filters["department"]
    selected_sap = filters["sap_location"]
    selected_bu = filters["business_unit"]
    selected_type = filters["inventory_type"]
    search = filters["search"]
    show_var_only = filters["show"]
    has_search = bool(
        # allowed_sap_codes is not None
        search
        or selected_department
        or selected_sap
        or selected_bu
        or selected_type
        or show_var_only == "variance"
    )

    filtered_locations = _apply_location_filters(cycle_locations, filters)
    curr_var_set = _apply_report_filters(curr_var_set, filters)
    if search:
        context["search"] = search
    if selected_department:
        context["selected_department"] = selected_department
    if selected_sap:
        context["selected_sap"] = selected_sap
    if selected_bu:
        context["selected_bu"] = selected_bu
    if selected_type:
        context["selected_type"] = selected_type
    if show_var_only == "variance":
        context["show_all"] = False
    else:
        context["show_all"] = True

    tk_locations, cs_locations = _report_locations(filtered_locations, curr_var_set, selected_type)
    context["tk_locations"] = tk_locations
    context["cs_locations"] = cs_locations
    if has_search:
        filtered_var_context = get_live_var_context(curr_var_set)
        context["has_search"] = True
        context["cs_abs_qty_filtered"] = filtered_var_context.get("cs_abs_qty")
        context["cs_avg_acc_filtered"] = filtered_var_context.get("cs_avg_acc")
        context["tk_abs_acc_filtered"] = filtered_var_context.get("tk_abs_acc")
        context["tk_abs_val_filtered"] = filtered_var_context.get("tk_abs_val")
        context["tk_net_acc_filtered"] = filtered_var_context.get("tk_net_acc")
        context["tk_net_val_filtered"] = filtered_var_context.get("tk_net_val")
        context["tk_count_value_filtered"] = filtered_var_context.get("tk_count_value")
        context["tk_book_value_filtered"] = filtered_var_context.get("tk_book_value")
    if has_search and not curr_var_set.exists():
        messages.error(request, "No matching part found.")
        return render(request, "variance/live_report.html", context)

    # Paginate variance results
    part_sap_matrix_context = get_part_sap_matrix(curr_var_set, tk_locations, cs_locations)
    rows = part_sap_matrix_context.get("rows", [])

    # Apply pagination using existing function
    rows_ordered = sorted(rows, key=lambda x: x["tk_abs_var"], reverse=True)

    pagination_context = get_paginated_obj(rows_ordered, request.GET.get("page_num", 1), request.GET.get("per_page_element", 12))

    context["variance_row_count"] = len(rows_ordered)
    context.update(pagination_context)
    context.update(part_sap_matrix_context)

    return render(request, "variance/live_report.html", context)


# json response for getting comments
@login_required
def get_comment(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        return json_error("No Plant is available in your approved scope.")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        return json_error(mark_safe(f"You do NOT have permission to view variance comment. {msg}"))

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        context["is_closed"] = True
        active_cycle = PICycle.objects.filter(plant=plant, status="CLOSED").order_by("-opened_at").first()
        if not active_cycle:
            return json_error("No active or closed cycle found for the plant.")

    can_manage, msg = check_permission(curr_user, plant, PERMISSION, True)
    context["can_decide"] = can_manage
    part_number = request.GET.get("part_number")
    if not part_number:
        return json_error("Part number is required.")

    var_set = exclude_excluded_parts(CycleVariance.objects.filter(cycle=active_cycle, plant=plant, part__part_number=part_number))
    # if not is_global_manager(curr_user) and not is_plant_manager(curr_user, plant):
    #     my_sap_list = my_sap_loc(curr_user, plant)
    #     var_set = var_set.filter(sap_location__code__in=my_sap_list)

    var_sap_code = list(var_set.exclude(variance_quantity=0).values_list("sap_code", flat=True).distinct())
    if not var_sap_code:
        return json_error("No variance found for the given part number in your scope.")

    json_context = {}
    json_context["can_comment"] = bool(can_manage and not context.get("is_closed"))
    json_context["var_sap_code"] = var_sap_code
    review_rows = []
    for sap_code in var_sap_code:
        curr_var = var_set.filter(sap_code=sap_code).first()
        curr_res = curr_var.resolutions.first()
        curr_comments = curr_var.comments.order_by("created_at").values("created_by__username", "body", "created_at")

        review_rows.append(
            {
                "variance_id": curr_var.id,
                "sap_code": sap_code,
                "sap_department": curr_var.sap_department,
                "is_cs": curr_var.is_cs,
                "book_count": float(curr_var.sap_quantity),
                "count_value": float(curr_var.count_quantity),
                "variance_quantity": float(curr_var.variance_quantity),
                "variance_value": float(curr_var.variance_value),
                "status": curr_res.status if curr_res else "Needs Review",
                "comments": [
                    {
                        "created_by": com["created_by__username"],
                        "body": com["body"],
                        "created_at": com["created_at"].strftime("%Y-%m-%d %H:%M") if com["created_at"] else "",
                    }
                    for com in curr_comments
                ],
                "resolution": {
                    "reason": curr_res.reason if curr_res and curr_res.reason else curr_res.status if curr_res else "",
                    "created_at": curr_res.created_at.strftime("%Y-%m-%d %H:%M") if curr_res and curr_res.created_at else "",
                    "created_by": curr_res.created_by.username if curr_res and curr_res.created_by else "",
                    "sap_document_number": curr_res.sap_document_number if curr_res else "",
                },
            }
        )
    json_context["review_rows"] = review_rows
    return json_success("", **json_context)


@login_required
def add_live_comment(request):
    if request.method != "POST":
        return json_error("Invalid request method.")
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        return json_error("No Plant is available in your approved scope.")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        return json_error(mark_safe(f"You do NOT have permission to add variance comment. {msg}"))

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        return json_error("Comments are locked because there is no active cycle.")

    comment = request.POST.get("comment", "").strip()
    if not comment:
        return json_error("Comment cannot be empty.")
    if len(comment) > 2000:
        return json_error("Comment cannot exceed 2000 characters.")

    var_set = exclude_excluded_parts(
        CycleVariance.objects.filter(cycle=active_cycle, plant=plant, id=request.POST.get("variance_id") or 0)
    )
    if not is_global_manager(curr_user) and not is_plant_manager(curr_user, plant):
        var_set = var_set.filter(sap_location__code__in=my_sap_loc(curr_user, plant))
    variance = var_set.first()
    if not variance:
        return json_error("Variance not found in your scope.")

    VarianceComment.objects.create(created_by=curr_user, body=comment, variance=variance)
    return json_success("Comment added successfully.")


@login_required
def post_batch_create(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION, True)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to create post batches. {msg}"))
        return redirect("core:home")

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        return json_error("No active cycle found for the plant.")
    post_data = request.POST
    filters = _report_filters(post_data)
    batch_name = post_data.get("batch_name", "").strip()
    batch_note = post_data.get("batch_note", "").strip()
    reason = post_data.get("reason", "").strip()
    part_numbers = post_data.getlist("part_number", [])
    if not batch_name:
        messages.error(request, "Batch name is required.")
        return _report_redirect(filters)

    if not part_numbers:
        messages.error(request, "No part numbers selected.")
        return _report_redirect(filters)

    post_batch_ref = PostBatch.objects.filter(cycle=active_cycle, name=batch_name).first()
    if post_batch_ref:
        messages.error(request, f"A post batch with name '{batch_name}' already exists.")
        return _report_redirect(filters)

    with transaction.atomic():
        var_set = exclude_excluded_parts(
            CycleVariance.objects.filter(
                cycle=active_cycle,
                plant=plant,
                part__part_number__in=part_numbers,
            )
            .exclude(variance_quantity=0)
            .exclude(Q(status="Posted") | Q(status="Not Post"))
        )
        allowed_sap_codes = _allowed_sap_codes(curr_user, plant)
        if allowed_sap_codes is not None:
            var_set = var_set.filter(sap_location__code__in=allowed_sap_codes)
        var_set = _apply_report_filters(var_set, filters)
        variances = list(
            var_set.select_related("part").annotate(
                has_included_batch=Exists(
                    PostBatchLine.objects.exclude(batch__status="Cancelled").filter(variance_id=OuterRef("pk"), is_included=True)
                ),
                first_resolution_id=Subquery(
                    VarianceResolution.objects.filter(variance_id=OuterRef("pk")).order_by("pk").values("pk")[:1]
                ),
            )
        )

        if not variances:
            messages.error(request, "No eligible variance lines were found for the selected parts.")
            return _report_redirect(filters)

        for var in variances:
            if var.has_included_batch:
                messages.error(
                    request,
                    f"Variance for part '{var.part.part_number}' in SAP {var.sap_code} already exists in a post batch.",
                )
                return _report_redirect(filters)

        var_set = var_set.filter(pk__in=[var.pk for var in variances])

        post_batch_ref = PostBatch.objects.create(
            cycle=active_cycle,
            name=batch_name,
            note=batch_note,
            created_by=curr_user,
        )
        missing_variances = [var for var in variances if var.first_resolution_id is None]
        if missing_variances:
            VarianceResolution.objects.bulk_create(
                [
                    VarianceResolution(
                        variance=var,
                        reason=reason,
                        status="To Post",
                        created_by=curr_user,
                        decided_by=curr_user,
                        decided_at=datetime.now().astimezone(),
                    )
                    for var in missing_variances
                ]
            )
            resolution_ids = dict(
                VarianceResolution.objects.filter(variance__in=missing_variances).order_by("-pk").values_list("variance_id", "pk")
            )
            for var in missing_variances:
                var.first_resolution_id = resolution_ids[var.pk]

        PostBatchLine.objects.bulk_create(
            [
                PostBatchLine(
                    variance_id=var.pk,
                    batch=post_batch_ref,
                    resolution_id=var.first_resolution_id,
                    part_number_snapshot=var.part.part_number,
                    variance_quantity_snapshot=var.variance_quantity,
                    variance_value_snapshot=var.variance_value,
                    movement_type="901" if var.variance_quantity > 0 else "902",
                )
                for var in variances
            ]
        )

        # Update reason for all resolutions if provided
        VarianceResolution.objects.filter(variance__in=var_set).filter(
            Q(reason="") | Q(reason__isnull=True),
        ).update(reason=reason)

        # Sync status: update both VarianceResolution and CycleVariance to "To Post"
        VarianceResolution.objects.filter(variance__in=var_set).update(status="To Post")
        var_set.update(status="To Post")
    messages.success(request, f"Post batch {batch_name} created successfully.")
    return _report_redirect(filters)


@login_required
def variance_export(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        return json_error("No Plant is available in your approved scope.")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        return json_error(f"You do NOT have permission to create post batches. {msg}")

    active_cycle = context["cycle_ref"]
    if not active_cycle:
        return json_error("No active cycle found for the plant.")

    filters = _report_filters(request.GET)
    curr_var_set = exclude_excluded_parts(CycleVariance.objects.filter(cycle=active_cycle, plant=plant))
    cycle_locations = CycleSAPLocation.objects.filter(cycle=active_cycle, is_active=True)
    allowed_sap_codes = _allowed_sap_codes(curr_user, plant)
    if allowed_sap_codes is not None:
        curr_var_set = curr_var_set.filter(sap_location__code__in=allowed_sap_codes)
        cycle_locations = cycle_locations.filter(sap_location__code__in=allowed_sap_codes)
    curr_var_set = _apply_report_filters(curr_var_set, filters)

    excel_context = get_live_var_context(curr_var_set)
    excel_context["curr_var_set"] = curr_var_set

    # Get locations for matrix
    filtered_locations = _apply_location_filters(cycle_locations, filters)
    tk_locations, cs_locations = _report_locations(filtered_locations, curr_var_set, filters["inventory_type"])

    # Generate Excel file
    excel_bytes = variance_export_excel_bytes(excel_context, curr_var_set, tk_locations, cs_locations)

    return http_excel(excel_bytes, f"{active_cycle.name}_Variance")
