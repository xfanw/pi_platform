from count.models import CountRecord
from django.db.models import Exists, OuterRef, Q, Sum
from decimal import Decimal
from cycles.models import BookInventoryLine, ExcludedPart
from site_setting.models import SAPLocation
from variance.models import CycleVariance


def exclude_excluded_parts(queryset):
    """Keep source variances up to date, but omit excluded part/location pairs from results."""
    exclusions = ExcludedPart.objects.filter(cycle_id=OuterRef("cycle_id"), part_id=OuterRef("part_id")).filter(
        Q(sap_location__isnull=True) | Q(sap_location_id=OuterRef("sap_location_id"))
    )
    return queryset.filter(~Exists(exclusions))


def _is_consigned(inventory_type, part):
    return inventory_type == "CONSIGNED" or part.cs_part


def sync_part_consignment(part):
    variances = CycleVariance.objects.filter(cycle_id=part.cycle_id, part_id=part.pk)
    if part.cs_part:
        variances.update(is_cs=True)
    else:
        consigned_location = SAPLocation.objects.filter(pk=OuterRef("sap_location_id"), inventory_type="CONSIGNED")
        variances.update(is_cs=Exists(consigned_location))


def create_variance(sap_book_ref, count_ref):
    if not sap_book_ref and not count_ref:
        return
    cycle = sap_book_ref.cycle if sap_book_ref else count_ref.cycle if count_ref else None
    plant = cycle.plant if cycle else None

    sap_location = None
    sap_code = None
    sap_department = None
    sap_inventory_type = None

    if sap_book_ref:
        sap_location = sap_book_ref.sap_location
        sap_code = sap_location.code if sap_location else None
        sap_department = sap_location.department if sap_location else None
        sap_inventory_type = sap_location.inventory_type if sap_location else None
    elif count_ref:
        sap_book_ref = BookInventoryLine.objects.filter(
            cycle=count_ref.cycle, part=count_ref.part, sap_location=count_ref.sap_location
        ).first()
        sap_location = count_ref.sap_location
        sap_code = sap_location.code if sap_location else None
        sap_department = sap_location.department if sap_location else None
        sap_inventory_type = sap_location.inventory_type if sap_location else None

    sap_qty = sap_book_ref.quantity if sap_book_ref else 0
    count_qty = Decimal(count_ref.quantity) if count_ref else 0
    part = sap_book_ref.part if sap_book_ref else count_ref.part if count_ref else None

    CycleVariance.objects.create(
        plant=plant,
        cycle=cycle,
        part=part,
        sap_location=sap_location,
        sap_code=sap_code,
        sap_department=sap_department,
        sap_inventory_type=sap_inventory_type or "",
        sap_quantity=sap_qty,
        count_quantity=count_qty,
        variance_quantity=count_qty - sap_qty,
        variance_value=float(count_qty - sap_qty) * float(part.price if part else 0),
        map_price=part.price if part else 0,
        is_cs=_is_consigned(sap_inventory_type, part),
    )


def _set_variance_sap(var_ref, sap_location, sap_quantity, variance_quantity):
    var_ref.sap_quantity = sap_quantity
    var_ref.variance_quantity = variance_quantity
    var_ref.sap_location = sap_location
    var_ref.sap_inventory_type = sap_location.inventory_type if sap_location else None
    var_ref.is_cs = _is_consigned(var_ref.sap_inventory_type, var_ref.part)
    if sap_location and sap_location.inventory_type == "CONSIGNED":
        var_ref.variance_value = 0
    else:
        var_ref.variance_value = variance_quantity * var_ref.map_price
    var_ref.status = "Settled" if variance_quantity == 0 else "Needs Review"


def update_variance_sap(sap_ref):
    sap_location = sap_ref.sap_location
    sap_code = sap_location.code if sap_location else None
    sap_department = sap_location.department if sap_location else None

    var_ref = CycleVariance.objects.filter(
        plant=sap_ref.cycle.plant,
        cycle=sap_ref.cycle,
        part=sap_ref.part,
        sap_code=sap_code,
    ).select_related("part").first()

    if var_ref:
        count_sum = (
            CountRecord.objects.filter(cycle=sap_ref.cycle, part=sap_ref.part, sap_location=sap_ref.sap_location).aggregate(
                total_quantity=Sum("quantity")
            )["total_quantity"]
            or 0
        )
        sap_qty = sap_ref.quantity if sap_ref else 0
        var_qty = count_sum - sap_qty
        _set_variance_sap(var_ref, sap_location, sap_qty, var_qty)
        var_ref.save()
    else:
        create_variance(sap_ref, None)


def delete_variance_sap(sap_ref):
    sap_location = sap_ref.sap_location
    sap_code = sap_location.code if sap_location else None

    var_ref = CycleVariance.objects.filter(
        plant=sap_ref.cycle.plant,
        cycle=sap_ref.cycle,
        part=sap_ref.part,
        sap_code=sap_code,
    ).select_related("part").first()

    if var_ref:
        var_qty = var_ref.count_quantity or 0
        _set_variance_sap(var_ref, sap_location, 0, var_qty)
        var_ref.save()


def replace_variance_sap(cycle, plant, old_lines, new_lines):
    variances = {}
    for variance in CycleVariance.objects.filter(cycle=cycle, plant=plant).select_related("part").order_by("pk"):
        variances.setdefault((variance.part_id, variance.sap_code), variance)

    updated = {}
    for line in old_lines:
        variance = variances.get((line.part_id, line.sap_location.code))
        if variance:
            _set_variance_sap(variance, line.sap_location, 0, variance.count_quantity or 0)
            updated[variance.pk] = variance

    new_book_lines = BookInventoryLine.objects.filter(cycle=cycle, sap_location__plant=plant).order_by()
    count_totals = {
        (row["part_id"], row["sap_location_id"]): row["total_quantity"]
        for row in CountRecord.objects.filter(
            cycle=cycle,
            part_id__in=new_book_lines.values("part_id"),
            sap_location_id__in=new_book_lines.values("sap_location_id"),
        )
        .values("part_id", "sap_location_id")
        .annotate(total_quantity=Sum("quantity"))
    }

    created = []
    for line in new_lines:
        location = line.sap_location
        key = (line.part_id, location.code)
        variance = variances.get(key)
        if variance:
            count_quantity = count_totals.get((line.part_id, location.pk)) or 0
            _set_variance_sap(variance, location, line.quantity, count_quantity - line.quantity)
            updated[variance.pk] = variance
        else:
            variance = CycleVariance(
                plant=plant,
                cycle=cycle,
                part=line.part,
                sap_location=location,
                sap_code=location.code,
                sap_department=location.department,
                sap_inventory_type=location.inventory_type or "",
                sap_quantity=line.quantity,
                count_quantity=0,
                variance_quantity=-line.quantity,
                variance_value=-line.quantity * line.part.price,
                map_price=line.part.price,
                is_cs=_is_consigned(location.inventory_type, line.part),
            )
            created.append(variance)
            variances[key] = variance

    if updated:
        CycleVariance.objects.bulk_update(
            updated.values(),
            ["sap_quantity", "variance_quantity", "sap_location", "sap_inventory_type", "variance_value", "status", "is_cs"],
            batch_size=500,
        )
    if created:
        CycleVariance.objects.bulk_create(created, batch_size=500)


def update_variance_count(count_ref):
    sap_location = count_ref.sap_location
    sap_code = sap_location.code if sap_location else None

    var_ref = CycleVariance.objects.filter(
        plant=count_ref.cycle.plant,
        cycle=count_ref.cycle,
        part=count_ref.part,
        sap_code=sap_code,
    ).select_related("part").first()

    if var_ref:
        count_sum = (
            CountRecord.objects.filter(cycle=count_ref.cycle, part=count_ref.part, sap_location=count_ref.sap_location).aggregate(
                total_quantity=Sum("quantity")
            )["total_quantity"]
            or 0
        )
        _set_variance_count(var_ref, count_sum, sap_location.inventory_type if sap_location else None)
        var_ref.save()
    else:
        create_variance(None, count_ref)


def _set_variance_count(variance, quantity, inventory_type):
    variance.count_quantity = quantity
    variance.variance_quantity = quantity - (variance.sap_quantity or 0)
    variance.variance_value = 0 if inventory_type == "CONSIGNED" else variance.variance_quantity * variance.map_price
    variance.is_cs = _is_consigned(inventory_type, variance.part)
    variance.status = "Settled" if variance.variance_quantity == 0 else "Needs Review"


def update_variance_counts(count_records, cycle, plant):
    """Update variances for a newly imported batch inside the caller's transaction."""
    groups = {}
    for record in count_records:
        key = (record.part_id, record.sap_location_id)
        if key in groups:
            first_record, record_count = groups[key]
            groups[key] = (first_record, record_count + 1)
        else:
            groups[key] = (record, 1)
    if not groups:
        return

    part_ids = {key[0] for key in groups}
    location_ids = {key[1] for key in groups}
    sap_codes = {record.sap_location.code for record, _ in groups.values()}
    totals = {
        (row["part_id"], row["sap_location_id"]): row["total_quantity"]
        for row in CountRecord.objects.filter(cycle=cycle, part_id__in=part_ids, sap_location_id__in=location_ids)
        .order_by()
        .values("part_id", "sap_location_id")
        .annotate(total_quantity=Sum("quantity"))
    }
    existing = {}
    for variance in (
        CycleVariance.objects.select_for_update()
        .filter(cycle=cycle, plant=plant, part_id__in=part_ids, sap_code__in=sap_codes)
        .prefetch_related("part")
        .order_by("pk")
    ):
        existing.setdefault((variance.part_id, variance.sap_code), variance)

    missing = {key: group for key, group in groups.items() if (key[0], group[0].sap_location.code) not in existing}
    book_quantities = {}
    if missing:
        for book in (
            BookInventoryLine.objects.filter(
                cycle=cycle,
                part_id__in={key[0] for key in missing},
                sap_location_id__in={key[1] for key in missing},
            )
            .order_by("pk")
            .values("part_id", "sap_location_id", "quantity")
        ):
            book_quantities.setdefault((book["part_id"], book["sap_location_id"]), book["quantity"])

    created = []
    updated = []
    for key, (record, record_count) in groups.items():
        location = record.sap_location
        variance = existing.get((record.part_id, location.code))
        if variance is not None:
            _set_variance_count(variance, totals[key], location.inventory_type)
            updated.append(variance)
            continue

        book_quantity = book_quantities.get(key, 0)
        variance_quantity = record.quantity - book_quantity
        variance = CycleVariance(
            plant=plant,
            cycle=cycle,
            part=record.part,
            sap_location=location,
            sap_code=location.code,
            sap_department=location.department,
            sap_inventory_type=location.inventory_type or "",
            sap_quantity=book_quantity,
            count_quantity=record.quantity,
            variance_quantity=variance_quantity,
            variance_value=variance_quantity * record.part.price,
            map_price=record.part.price,
            is_cs=_is_consigned(location.inventory_type, record.part),
        )
        if record_count > 1:
            _set_variance_count(variance, totals[key], location.inventory_type)
        created.append(variance)

    if updated:
        CycleVariance.objects.bulk_update(updated, ["count_quantity", "variance_quantity", "variance_value", "status", "is_cs"], batch_size=500)
    if created:
        CycleVariance.objects.bulk_create(created, batch_size=500)


def delete_variance_count(count_ref):
    sap_location = count_ref.sap_location
    sap_code = sap_location.code if sap_location else None

    var_ref = CycleVariance.objects.filter(
        plant=count_ref.cycle.plant,
        cycle=count_ref.cycle,
        part=count_ref.part,
        sap_code=sap_code,
    ).select_related("part").first()

    if var_ref:
        _subtract_variance_count(var_ref, count_ref.quantity, sap_location.inventory_type if sap_location else None)
        var_ref.save()


def _subtract_variance_count(variance, quantity, inventory_type):
    variance.count_quantity -= quantity
    variance.variance_quantity -= quantity
    variance.variance_value = 0 if inventory_type == "CONSIGNED" else variance.variance_quantity * variance.map_price
    variance.is_cs = _is_consigned(inventory_type, variance.part)
    variance.status = "Settled" if variance.variance_quantity == 0 else "Needs Review"


def delete_variance_counts(count_records, cycle, plant):
    """Apply grouped count removals inside the caller's transaction."""
    groups = list(
        count_records.order_by()
        .values("part_id", "sap_location__code", "sap_location__inventory_type")
        .annotate(total_quantity=Sum("quantity"))
    )
    if not groups:
        return

    adjustments = {(group["part_id"], group["sap_location__code"]): group for group in groups}
    part_ids = {key[0] for key in adjustments}
    sap_codes = {key[1] for key in adjustments}
    variances = (
        CycleVariance.objects.select_for_update()
        .filter(cycle=cycle, plant=plant, part_id__in=part_ids, sap_code__in=sap_codes)
        .prefetch_related("part")
        .order_by("pk")
    )
    updated = []
    for variance in variances:
        group = adjustments.pop((variance.part_id, variance.sap_code), None)
        if group is not None:
            _subtract_variance_count(variance, group["total_quantity"], group["sap_location__inventory_type"])
            updated.append(variance)
    if updated:
        CycleVariance.objects.bulk_update(updated, ["count_quantity", "variance_quantity", "variance_value", "status", "is_cs"], batch_size=500)
