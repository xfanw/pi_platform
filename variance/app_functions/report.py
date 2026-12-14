from django.db.models import Count, F, Q, Sum
from django.db.models.functions import Abs

from variance.app_functions.variance import exclude_excluded_parts


def tk_accuracies(book_value, count_value, net_variance, abs_variance):
    if not book_value and not count_value:
        return 100, 100

    if not book_value:
        return 0, 0

    net = (1 - min(abs(net_variance), abs(book_value)) / max(abs(net_variance), abs(book_value))) * 100
    absolute = (1 - min(abs_variance, abs(book_value)) / max(abs_variance, abs(book_value))) * 100
    return net, absolute


def get_live_var_context(curr_var_set):
    curr_var_set = exclude_excluded_parts(curr_var_set)
    context = {
        "cycle_name": "",
        "tk_book_value": 0,
        "tk_book_quantity": 0,
        "tk_count_value": 0,
        "tk_count_quantity": 0,
        "tk_net_val": 0,
        "tk_net_acc": 0,
        "tk_abs_val": 0,
        "tk_abs_acc": 0,
        "cs_line_count": 0,
        "cs_avg_acc": 0,
        "cs_abs_qty": 0,
    }

    first_variance = curr_var_set.select_related("cycle").first()
    if first_variance is None:
        return context

    context["cycle_name"] = first_variance.cycle.name

    tk_variances = curr_var_set.filter(sap_inventory_type="FII_OWNED")
    if tk_variances.exists():
        tk_values = tk_variances.aggregate(
            book_value=Sum(F("sap_quantity") * F("map_price")),
            book_quantity=Sum("sap_quantity"),
            count_value=Sum(F("count_quantity") * F("map_price")),
            count_quantity=Sum("count_quantity"),
            net_variance=Sum("variance_value"),
            abs_variance=Sum(Abs("variance_value")),
        )

        tk_book_value = tk_values["book_value"] or 0
        tk_book_quantity = tk_values["book_quantity"] or 0
        tk_count_value = tk_values["count_value"] or 0
        tk_count_quantity = tk_values["count_quantity"] or 0
        tk_net_variance = tk_values["net_variance"] or 0
        tk_abs_variance = tk_values["abs_variance"] or 0

        context["tk_book_value"] = tk_book_value
        context["tk_book_quantity"] = tk_book_quantity
        context["tk_count_value"] = tk_count_value
        context["tk_count_quantity"] = tk_count_quantity
        context["tk_net_val"] = tk_net_variance
        context["tk_net_acc"], context["tk_abs_acc"] = tk_accuracies(tk_book_value, tk_count_value, tk_net_variance, tk_abs_variance)
        context["tk_abs_val"] = tk_abs_variance
    cs_variances = curr_var_set.filter(sap_inventory_type="CONSIGNED")
    if cs_variances.exists():
        cs_values = cs_variances.aggregate(line_count=Count("id"), abs_qty=Sum(Abs("variance_quantity")))
        context["cs_line_count"] = cs_values["line_count"]
        context["cs_abs_qty"] = cs_values["abs_qty"] or 0

        accuracy_total = 0
        accuracy_count = 0
        for variance in cs_variances.only("sap_quantity", "count_quantity").iterator():
            accuracy_total += variance.qty_accuracy
            accuracy_count += 1
        context["cs_avg_acc"] = accuracy_total / accuracy_count if accuracy_count else 0

    return context


def get_part_sap_matrix(curr_var_set, tk_locations, cs_locations):
    from cycles.app_models.inventory_models import PartMaster

    curr_var_set = exclude_excluded_parts(curr_var_set)
    tk_filter = Q(sap_inventory_type="FII_OWNED")
    cs_filter = Q(sap_inventory_type="CONSIGNED")
    parts = list(
        curr_var_set.values("part__part_number").annotate(
            tk_count=Count("id", filter=tk_filter),
            tk_var_qty=Sum("variance_quantity", filter=tk_filter),
            tk_var_val=Sum(F("variance_quantity") * F("map_price"), filter=tk_filter),
            cs_count=Count("id", filter=cs_filter),
            cs_var_qty=Sum("variance_quantity", filter=cs_filter),
            cs_abs_qty=Sum(Abs("variance_quantity"), filter=cs_filter),
            cs_book_qty=Sum("sap_quantity", filter=cs_filter),
        )
    )
    if not parts:
        return {"rows": []}

    part_refs = {}
    for part in PartMaster.objects.filter(part_number__in=curr_var_set.values("part__part_number")):
        part_refs.setdefault(part.part_number, part)

    statuses = {}
    for part_number, status in curr_var_set.exclude(status="Settled").values_list("part__part_number", "status").distinct():
        if status is not None:
            statuses.setdefault(part_number, set()).add(status)

    lines = []
    part_sap_matrix = {}
    for part_number, sap_code, variance_quantity in curr_var_set.values_list("part__part_number", "sap_code", "variance_quantity"):
        part_sap_matrix[(part_number, sap_code)] = variance_quantity
    for part_values in parts:
        part = part_values["part__part_number"]
        inventory_type = []

        if part_values["tk_count"]:
            inventory_type.append("TK")
        tk_var_qty = part_values["tk_var_qty"] or 0
        tk_var_val = part_values["tk_var_val"] or 0

        if part_values["cs_count"]:
            inventory_type.append("CS")
        cs_var_qty = part_values["cs_var_qty"] or 0
        cs_abs_qty = part_values["cs_abs_qty"] or 0
        cs_book_qty = part_values["cs_book_qty"] or 0

        resolution_class = "review"
        if tk_var_qty == 0 and cs_var_qty == 0:
            resolution_status = "Settled"
            resolution_class = "settled"
        else:
            resolution_status = statuses.get(part, set())
            if len(resolution_status) > 1:
                if "To Post" in resolution_status:
                    resolution_status = "Partially Settled"
                elif "Not Post" in resolution_status and "Posted" in resolution_status:
                    resolution_status = "Partially Settled"
                else:
                    resolution_status = "Partially Settled"
            else:
                if "To Post" in resolution_status:
                    resolution_status = "To Post"
                    resolution_class = "to-post"
                elif "Not Post" in resolution_status:
                    resolution_status = "Not Post"
                    resolution_class = "not-post"
                elif "Posted" in resolution_status:
                    resolution_status = "Fully Posted"
                    resolution_class = "posted"
                else:
                    resolution_status = "Review Needed"

        cs_accuracy = 0
        if "CS" in inventory_type:
            if cs_var_qty >= cs_book_qty:
                cs_accuracy = 0
            else:
                if cs_var_qty == 0:
                    cs_accuracy = 100
                else:
                    cs_accuracy = round(
                        min(cs_book_qty, cs_book_qty + cs_var_qty) / max(cs_book_qty, cs_book_qty + cs_var_qty) * 100, 2
                    )
        lines.append(
            {
                "part": part_refs.get(part),
                "inventory_type": "/".join(inventory_type) if inventory_type else "-- --",
                "resolution_status": resolution_status,
                "resolution_class": resolution_class,
                "has_tk": "TK" in inventory_type,
                "has_cs": "CS" in inventory_type,
                "tk_cells": [part_sap_matrix.get((part, tk_loc["code"]), "-- --") for tk_loc in tk_locations],
                "tk_var_qty": tk_var_qty,
                "tk_var_value": tk_var_val,
                "tk_abs_var": abs(tk_var_val),
                "cs_cells": [part_sap_matrix.get((part, cs_loc["code"]), "-- --") for cs_loc in cs_locations],
                "cs_var_qty": cs_var_qty,
                "cs_abs_qty": cs_abs_qty,
                "cs_accuracy": cs_accuracy,
            }
        )
    return {"rows": lines}
