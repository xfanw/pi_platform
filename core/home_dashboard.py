from io import BytesIO
from urllib.parse import urlencode

from django.db.models import Count, F, Max, Q, Sum
from django.db.models.functions import Abs
from django.urls import reverse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from audit.app_functions.exclusions import eligible_audit_records
from audit.models import AuditPlan, AuditRecord
from cycles.models import BookInventoryLine, CycleSAPLocation, CycleTagRange
from variance.app_functions.report import tk_accuracies
from variance.app_models.vairiance_models import CycleVariance
from variance.models import PostBatch
from variance.app_models.capture_models import PICapture


def _event(label, timestamp, user):
    if not timestamp:
        return label
    timestamp = timezone.localtime(timestamp) if timezone.is_aware(timestamp) else timestamp
    name = user.get_username() if user else "Unknown user"
    return f"{label} · {name} · {timestamp:%Y-%m-%d %H:%M}"


def cycle_stages(cycle, allowed_codes):
    tags = CycleTagRange.objects.filter(cycle=cycle)
    books = BookInventoryLine.objects.filter(cycle=cycle)
    variance = CycleVariance.objects.filter(cycle=cycle)
    counts = cycle.count_records.all()
    plans = AuditPlan.objects.filter(cycle=cycle)
    if allowed_codes is not None:
        tags = tags.filter(sap_location__code__in=allowed_codes)
        books = books.filter(sap_location__code__in=allowed_codes)
        variance = variance.filter(sap_location__code__in=allowed_codes)
        counts = counts.filter(sap_location__code__in=allowed_codes)
        departments = CycleSAPLocation.objects.filter(cycle=cycle, is_active=True, sap_location__code__in=allowed_codes).values_list(
            "sap_location__department", flat=True
        )
        plans = plans.filter(department__in=departments)

    tag = tags.select_related("created_by").order_by("created_at", "pk").first()
    book = books.select_related("created_by").order_by("created_at", "pk").first()
    baseline = (
        PICapture.objects.filter(cycle=cycle, capture_type="BASELINE", processing_status="COMPLETE")
        .select_related("captured_by")
        .order_by("captured_at", "pk")
        .first()
    )
    final = (
        PICapture.objects.filter(cycle=cycle, capture_type="FIVE_DAY_FINAL", processing_status="COMPLETE")
        .select_related("captured_by")
        .order_by("captured_at", "pk")
        .first()
    )
    post = PostBatch.objects.filter(cycle=cycle, status="Posted").select_related("confirmed_by").order_by("confirmed_at", "pk").first()
    plan = plans.select_related("created_by").order_by("created_at", "pk").first()
    audit_finished_at = plans.aggregate(latest=Max("results_submitted_at"))["latest"]
    audit_records = eligible_audit_records(AuditRecord.objects.filter(plan__cycle=cycle, selected=True))
    if allowed_codes is not None:
        audit_records = audit_records.filter(sap_location__code__in=allowed_codes)
    audit_counts = audit_records.aggregate(
        total=Count("id"),
        reviewed=Count("id", filter=Q(result_status__in=("Correct", "Error"))),
    )
    variance_counts = variance.aggregate(
        total=Count("id"),
        inputed=Count("id", filter=Q(count_quantity__gte=0)),
    )

    def stage(label, done, current, note, tooltip, started_at, finished_at, show_start=True):
        state = "done" if done else "cur" if current else ""
        return {
            "label": label,
            "state": state,
            "note": note,
            "tooltip": tooltip,
            "time_label": "Finished" if done else "Started" if current and show_start else "",
            "time": finished_at if done else started_at if current and show_start else None,
        }

    opened_event = _event("PI opened", cycle.opened_at, cycle.opened_by)
    tag_event = _event("Tag range", tag.created_at, tag.created_by) if tag else "Ends when tag range is uploaded"
    book_event = _event("Book loaded", book.created_at, book.created_by) if book else "Ends when SAP inventory is uploaded"
    plan_event = _event("Audit plan", plan.created_at, plan.created_by) if plan else "Starts with the first audit plan"
    baseline_event = _event("Baseline", baseline.captured_at, baseline.captured_by) if baseline else "Ends at Baseline"
    post_event = _event("First post", post.confirmed_at, post.confirmed_by) if post else "Ends at first posted batch"
    final_event = _event("5-Day Final", final.captured_at, final.captured_by) if final else "Ends at 5-Day Final"
    closed_event = _event("Closed", cycle.closed_at, cycle.closed_by) if cycle.closed_at else "Ends when the PI cycle is closed"
    stages = [
        stage("Setup", bool(tag), not tag, "", f"{opened_event} → {tag_event}", cycle.opened_at, tag.created_at if tag else None),
        stage(
            "Book loaded",
            bool(tag and book),
            bool(tag and not book),
            f"{books.count():,} book lines",
            f"{tag_event} → {book_event}",
            tag.created_at if tag else None,
            book.created_at if book else None,
        ),
        stage(
            "Counting",
            bool(baseline),
            bool(tag and book and not baseline),
            f"{counts.count():,} records",
            f"{book_event} → {baseline_event}",
            book.created_at if book else None,
            baseline.captured_at if baseline else None,
        ),
        stage(
            "Audit",
            plan and audit_counts["reviewed"] == audit_counts["total"] and audit_counts["total"] > 0,
            bool(baseline),
            f"{audit_counts['reviewed']:,} / {audit_counts['total']:,} records reviewed",
            f"{plan_event} → Latest audit submission",
            plan.created_at if plan else None,
            audit_finished_at,
        ),
        stage(
            "Variance review",
            bool(post),
            bool(baseline and not post),
            f"{variance_counts['inputed']:,} / {variance_counts['total']:,}",
            f"{baseline_event} → {post_event}",
            baseline.captured_at if baseline else None,
            post.confirmed_at if post else None,
        ),
        stage(
            "5-Day",
            bool(final),
            bool(post and not final),
            "",
            f"{post_event} → {final_event}",
            post.confirmed_at if post else None,
            final.captured_at if final else None,
        ),
        stage(
            "Closed",
            cycle.status == "CLOSED",
            bool(final and cycle.status != "CLOSED"),
            "",
            closed_event,
            None,
            cycle.closed_at,
            show_start=False,
        ),
    ]
    return stages


def variance_summary_rows(variances, view, can_live, can_location):
    group_key = {"sap": "sap_code", "own": "sap_department", "bu": "part__business_unit"}[view]
    tk = Q(is_cs=False)
    cs = Q(is_cs=True)
    groups = list(
        variances.order_by()
        .values(group_key)
        .annotate(
            pns=Count("part_id", distinct=True),
            var_pns=Count("part_id", filter=~Q(variance_quantity=0), distinct=True),
            tk_count=Count("id", filter=tk),
            cs_count=Count("id", filter=cs),
            tk_book=Sum(F("sap_quantity") * F("map_price"), filter=tk),
            tk_count_value=Sum(F("count_quantity") * F("map_price"), filter=tk),
            tk_net=Sum("variance_value", filter=tk),
            tk_abs=Sum(Abs("variance_value"), filter=tk),
            cs_abs_qty=Sum(Abs("variance_quantity"), filter=cs),
        )
        .order_by(group_key)
    )
    cs_totals = {}
    cs_rows = (
        variances.filter(cs)
        .select_related("part")
        .only(
            "sap_code",
            "sap_department",
            "part__business_unit",
            "sap_quantity",
            "count_quantity",
            "variance_quantity",
        )
    )
    for row in cs_rows.iterator():
        key = row.part.business_unit if view == "bu" else getattr(row, group_key)
        cs_totals[key] = cs_totals.get(key, 0) + row.qty_accuracy

    for row in groups:
        key = row[group_key]
        row["group"] = key or "(Unassigned)"
        row["types"] = " / ".join(name for name, count in (("TK", row["tk_count"]), ("CS", row["cs_count"])) if count)
        row["tk_acc"] = row["tk_abs_acc"] = None
        row["cs_qty_acc"] = cs_totals.get(key, 0) / row["cs_count"] if row["cs_count"] else None
        if row["tk_count"]:
            row["tk_book"] = row["tk_book"] or 0
            row["tk_net"] = row["tk_net"] or 0
            row["tk_acc"], row["tk_abs_acc"] = tk_accuracies(
                row["tk_book"], row["tk_count_value"] or 0, row["tk_net"], row["tk_abs"] or 0
            )
        row["url"] = ""
        if key and view == "sap" and can_location:
            row["url"] = reverse("variance:variance_by_sap_location") + "?" + urlencode({"sap_location": key, "show": "all"})
        elif key and can_live:
            param = {"sap": "sap_location", "own": "department", "bu": "business_unit"}[view]
            row["url"] = reverse("variance:variance_live_report") + "?" + urlencode({param: key, "show": "all"})
    return groups


def variance_summary_excel_bytes(rows, view):
    workbook = Workbook()
    sheet = workbook.active
    group_label = {"sap": "Summary by SAP Location", "own": "Summary by Ownership", "bu": "Summary by Bussiness Unit"}[view]
    sheet.title = group_label
    sheet.append(
        (group_label, "Types", "P/Ns", "Var. P/Ns", "TK Book", "TK Net Var.", "TK Acc.", "TK Abs Acc.", "CS Abs Qty", "CS Qty Acc.")
    )
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="103B6D")
        cell.fill = PatternFill("solid", fgColor="DDEEFF")
    for row_index, row in enumerate(rows, start=2):
        sheet.append(
            (
                row["group"],
                row["types"],
                row["pns"],
                row["var_pns"],
                row["tk_book"] if row["tk_count"] else "-- --",
                row["tk_net"] if row["tk_count"] else "-- --",
                row["tk_acc"] if row["tk_acc"] is not None else "-- --",
                row["tk_abs_acc"] if row["tk_abs_acc"] is not None else "-- --",
                row["cs_abs_qty"] if row["cs_count"] else "-- --",
                row["cs_qty_acc"] if row["cs_qty_acc"] is not None else "-- --",
            )
        )
        sheet.cell(row=row_index, column=1).data_type = "s"
        for column in (5, 6):
            sheet.cell(row=row_index, column=column).number_format = '"$"#,##0.##;[Red]"$"-#,##0.##'
        for column in (7, 8, 10):
            sheet.cell(row=row_index, column=column).number_format = '0.0"%"'
        sheet.cell(row=row_index, column=9).number_format = "#,##0.####"
    for column, width in enumerate((24, 16, 14, 14, 20, 20, 14, 16, 18, 16), start=1):
        sheet.column_dimensions[get_column_letter(column)].width = width
    sheet.freeze_panes = "B2"
    sheet.auto_filter.ref = sheet.dimensions
    output = BytesIO()
    workbook.save(output)
    workbook.close()
    return output.getvalue()


def audit_summary(cycle, allowed_codes):
    locations = CycleSAPLocation.objects.filter(cycle=cycle, is_active=True)
    records = eligible_audit_records(AuditRecord.objects.filter(plan__cycle=cycle, selected=True))
    if allowed_codes is not None:
        locations = locations.filter(sap_location__code__in=allowed_codes)
        records = records.filter(sap_location__code__in=allowed_codes)
    reviewed = Q(result_status__in=("Correct", "Error"))
    correct = Q(result_status="Correct")
    totals = records.aggregate(
        lines=Count("id", filter=reviewed, distinct=True),
        correct=Count("id", filter=correct, distinct=True),
        errors=Count("id", filter=Q(result_status="Error"), distinct=True),
        corrected=Count("id", filter=Q(audit_corrections__status="Applied"), distinct=True),
    )
    counts = {
        row["sap_location__code"]: row
        for row in records.order_by()
        .values("sap_location__code")
        .annotate(
            total_lines=Count("id", distinct=True),
            processed=Count("id", filter=~Q(result_status="Pending"), distinct=True),
            lines=Count("id", filter=reviewed, distinct=True),
            correct=Count("id", filter=correct, distinct=True),
        )
    }
    by_location = []
    for code in locations.order_by("sap_location__code").values_list("sap_location__code", flat=True).distinct():
        values = counts.get(code)
        if not values:
            continue
        accuracy = values["correct"] * 100 / values["lines"] if values["lines"] else None
        width = max(4, min(100, round((accuracy - 90) * 10))) if accuracy is not None else 0
        by_location.append(
            {
                "code": code,
                "lines": values["lines"],
                "total_lines": values["total_lines"],
                "processed": values["processed"],
                "progress": round(values["processed"] * 100 / values["total_lines"], 1),
                "accuracy": accuracy,
                "width": width,
            }
        )
    by_location.sort(key=lambda row: (row["accuracy"] is None, row["accuracy"] or 0, row["code"]))
    totals["accuracy"] = totals["correct"] * 100 / totals["lines"] if totals["lines"] else None
    totals["by_location"] = by_location
    return totals
