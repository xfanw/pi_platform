from django.db.models import F

from audit.app_functions.exclusions import eligible_audit_candidates, eligible_audit_records
from audit.models import AuditCandidate, AuditRecord
from django.db import transaction

from count.models import CycleTagDetail
from variance.models import CycleVariance


def generate_audit_records(audit_plan, count_records, curr_user):
    """
    Efficiently generate AuditRecord entries from count_records with minimal DB queries.
    Takes snapshots of key fields from CountRecord at the time of audit generation.

    Optimization strategy:
    - Delete existing records in single query
    - Prefetch related objects to avoid N+1 queries
    - Batch variance lookups instead of per-record queries
    - Batch tag lookups instead of per-record queries
    - Use bulk_create with batch_size for memory efficiency
    - Minimize field transformations and lookups
    """
    # Single query to delete existing records
    AuditRecord.objects.filter(plan=audit_plan).delete()

    # Prefetch related objects to avoid N+1 queries
    count_records = count_records.select_related("sap_location", "physical_location", "sub_location", "part")

    # First pass: collect IDs for batch lookups
    count_records_list = list(count_records)

    if not count_records_list:
        return []

    sap_location_ids = set()
    part_ids = set()
    tag_numbers = set()

    for count_record in count_records_list:
        sap_location_ids.add(count_record.sap_location_id)
        part_ids.add(count_record.part_id)
        if count_record.tag_number:
            tag_numbers.add(count_record.tag_number)

    # Batch prefetch all variance records (single query)
    variances_map = {}
    if sap_location_ids and part_ids:
        variances = CycleVariance.objects.filter(cycle=audit_plan.cycle, sap_location_id__in=sap_location_ids, part_id__in=part_ids)
        for variance in variances:
            variances_map[(variance.sap_location_id, variance.part_id)] = variance

    # Batch prefetch all tag details (single query instead of N queries!)
    tags_map = {}
    if tag_numbers:
        tags = CycleTagDetail.objects.filter(tag_number__in=tag_numbers)
        for tag in tags:
            tags_map[tag.tag_number] = tag

    # Build audit records list in memory (no DB calls)
    audit_records_to_create = []

    for count_record in count_records_list:
        # Get cached variance record
        variance_key = (count_record.sap_location_id, count_record.part_id)
        variance = variances_map.get(variance_key)

        # Get cached tag record
        tag = tags_map.get(count_record.tag_number) if count_record.tag_number else None

        # Build snapshot strings efficiently (avoid if/else for each field)
        physical_location_name = count_record.physical_location.name if count_record.physical_location else ""
        sub_location_name = count_record.sub_location.name if count_record.sub_location else ""

        audit_records_to_create.append(
            AuditRecord(
                plan=audit_plan,
                source_count_record=count_record,
                candidate=None,
                sap_location=count_record.sap_location,
                physical_location=count_record.physical_location,
                sub_location=count_record.sub_location,
                variance=variance,
                tag_number=tag,
                sap_location_code=count_record.sap_location.code,
                physical_location_snapshot=physical_location_name,
                sub_location_snapshot=sub_location_name,
                tag_number_snapshot=count_record.tag_number,
                part_number_snapshot=count_record.part.part_number,
                count_quantity_snapshot=count_record.quantity,
                price_snapshot=count_record.part.price,
                selected=False,
                created_by=curr_user,
                page_number=0,
            )
        )

    # Bulk create with batching to manage memory for large datasets
    if audit_records_to_create:
        record_set = AuditRecord.objects.bulk_create(audit_records_to_create, batch_size=1000)
    else:
        record_set = []

    return record_set


def init_candidates(audit_plan, curr_user):
    """
    Initialize audit candidates from audit records.

    Leverages the existing variance foreign key on AuditRecord to:
    - Fetch all audit records with their variance in one query
    - Group in-memory by variance (no additional queries)
    - Create one candidate per unique variance
    - Link audit records to candidates in bulk
    """
    # Fetch all audit records with their related variance in a single query
    audit_records = list(audit_plan.records.select_related("variance", "variance__part", "variance__sap_location").all())

    # Group audit records by variance, counting them in-memory
    variance_groups = {}
    for record in audit_records:
        if record.variance:
            if record.variance.id not in variance_groups:
                variance_groups[record.variance.id] = {"variance": record.variance, "records": []}
            variance_groups[record.variance.id]["records"].append(record)

    # Create candidates from variance groups
    candidates_to_create = []
    for var_data in variance_groups.values():
        var_ref = var_data["variance"]
        part_ref = var_ref.part
        record_count = len(var_data["records"])

        candidates_to_create.append(
            AuditCandidate(
                plan=audit_plan,
                sap_location=var_ref.sap_location,
                variance_record=var_ref,
                part=part_ref,
                part_number_snapshot=part_ref.part_number,
                description_snapshot=part_ref.description,
                book_value=var_ref.sap_quantity * var_ref.map_price,
                map_price=var_ref.map_price,
                variance_value=var_ref.variance_value,
                abs_variance=abs(var_ref.variance_value),
                count_records=record_count,
                location_count=AuditRecord.objects.filter(variance=var_ref).values("physical_location_snapshot").distinct().count(),
                sub_location_count=AuditRecord.objects.filter(variance=var_ref).values("sub_location_snapshot").distinct().count(),
                tag_count=AuditRecord.objects.filter(variance=var_ref).values("tag_number_snapshot").distinct().count(),
                created_by=curr_user,
                coverage_pct=0,
            )
        )

    if candidates_to_create:
        candidate_set = AuditCandidate.objects.bulk_create(candidates_to_create, batch_size=1000)

        # Map variance IDs to created candidates
        variance_id_to_candidate = {}
        for candidate in candidate_set:
            variance_id_to_candidate[candidate.variance_record_id] = candidate

        # Link audit records to their candidates
        for record in audit_records:
            if record.variance and record.variance.id in variance_id_to_candidate:
                record.candidate = variance_id_to_candidate[record.variance.id]

        AuditRecord.objects.bulk_update(audit_records, ["candidate"], batch_size=1000)


@transaction.atomic
def regenerate_candidates(plan_ref, curr_user):
    target_count = plan_ref.target_count
    top_80_target = int(target_count * plan_ref.value_pct / 100)

    top_80_count_real, small_audit = generate_top_80_candidates(plan_ref, top_80_target, curr_user)

    if small_audit:
        # Variance and MAP > 100
        top_variance_target = min(target_count - top_80_count_real, int(target_count * plan_ref.variance_pct / 100))
        real_top_variance_count = generate_top_variance_candidates(plan_ref, top_variance_target, curr_user)
        # MAP
        top_map_target = min(target_count - top_80_count_real - real_top_variance_count, int(target_count * plan_ref.map_pct / 100))
        real_top_map_count = generate_top_map_candidates(plan_ref, top_map_target, curr_user)

        plan_ref.real_top_80_count = top_80_count_real
        plan_ref.real_variance_count = real_top_variance_count
        plan_ref.real_map_count = real_top_map_count
        plan_ref.real_total_count = top_80_count_real + real_top_variance_count + real_top_map_count
        plan_ref.save()
    else:
        # 10% MAP
        top_map_target = min(target_count - top_80_count_real, int(target_count * plan_ref.map_pct / 100))
        real_top_map_count = generate_top_map_candidates(plan_ref, top_map_target, curr_user)
        # 5% of abs variance
        top_variance_target = min(
            target_count - top_80_count_real - real_top_map_count, int(target_count * plan_ref.variance_pct / 100)
        )
        real_top_variance_count = generate_top_variance_candidates(plan_ref, top_variance_target, curr_user)

        plan_ref.real_top_80_count = top_80_count_real
        plan_ref.real_variance_count = real_top_variance_count
        plan_ref.real_map_count = real_top_map_count
        plan_ref.real_total_count = top_80_count_real + real_top_variance_count + real_top_map_count
        plan_ref.save()


def generate_top_80_candidates_old(plan_ref, top_80_target, curr_user):
    candidate_set = (
        eligible_audit_candidates(AuditCandidate.objects.filter(plan=plan_ref, records__selected=False))
        .distinct()
        .order_by("-book_value")
    )

    if not candidate_set:
        return 0, False

    top_80_count_real = sum(item.count_records for item in candidate_set)
    book_set = []
    not_selected_book_set = []
    small_audit = False
    partial_selected = None
    partial_count = 0
    non_selected_sum = 0
    if top_80_count_real >= plan_ref.target_count:
        temp_sum = 0

        for item in candidate_set:
            if temp_sum >= top_80_target:
                item.selection_reason += "Top 80% (Not Selected)"
                not_selected_book_set.append(item)
                non_selected_sum += item.count_records
                if non_selected_sum >= top_80_count_real * 80 / 100:
                    break
            else:
                partial_selected = item
                partial_count = min(item.count_records, top_80_target - temp_sum)
                item.selected_records = partial_count
                item.updated_by = curr_user
                item.selection_reason += "Top 80% Value"
                item.coverage_pct = 100
                book_set.append(item)
                temp_sum += partial_count
                non_selected_sum = temp_sum

        top_80_count_real = temp_sum
    else:
        book_set = candidate_set
        for item in book_set:
            item.selected_records = item.count_records
            item.updated_by = curr_user
            item.coverage_pct = 100
            item.selection_reason += "Top 80% Value"
        small_audit = True
    AuditCandidate.objects.bulk_update(not_selected_book_set, ["selection_reason"])
    AuditCandidate.objects.bulk_update(book_set, ["selected_records", "updated_by", "selection_reason", "coverage_pct"])
    # Batch update selected records
    if book_set:
        AuditRecord.objects.filter(plan=plan_ref, candidate__in=book_set).update(selected=True)

    if partial_selected:
        partial_selected.refresh_from_db()
        partial_selected.coverage_pct = partial_count / partial_selected.count_records * 100
        partial_selected.save()
        unselect_count = partial_selected.count_records - partial_count
        if unselect_count:
            update_set = AuditRecord.objects.filter(candidate=partial_selected).order_by("-count_quantity_snapshot", "id")[
                partial_count:
            ]
            for record in update_set:
                record.selected = False
            AuditRecord.objects.bulk_update(update_set, ["selected"])

    return top_80_count_real, small_audit


def generate_top_80_candidates(plan_ref, top_80_target, curr_user):
    audit_record_set = (
        eligible_audit_records(AuditRecord.objects.filter(plan=plan_ref, selected=False))
        .distinct()
        .annotate(book_inventory=F("count_quantity_snapshot") * F("price_snapshot"))
        .order_by(
            "-book_inventory",
            "part_number_snapshot",
            "sap_location__code",
            "physical_location_snapshot",
            "sub_location_snapshot",
            "tag_number_snapshot",
        )
    )

    audit_records = list(audit_record_set)
    if not audit_records:
        return 0, False

    audit_record_dict = {}
    top_10_records = audit_records[:10]
    for record in top_10_records:
        record.locked = True
    AuditRecord.objects.bulk_update(top_10_records, ["locked"])

    for record in audit_records:

        if record.part_number_snapshot not in audit_record_dict:
            audit_record_dict[record.part_number_snapshot] = {
                "record_len": 0,
                "selected_len": 0,
                "map_price": float(record.price_snapshot),
                "records": [],
            }
        audit_record_dict[record.part_number_snapshot]["records"].append(record)
        audit_record_dict[record.part_number_snapshot]["record_len"] += 1

    def update_candidates(part_reasons, selected_records):
        location_counts = {}
        for record in audit_records:
            key = (record.part_number_snapshot, record.sap_location_id)
            if record.part_number_snapshot in part_reasons:
                counts = location_counts.setdefault(key, {"record_len": 0, "selected_len": 0})
                counts["record_len"] += 1
        for record in selected_records:
            key = (record.part_number_snapshot, record.sap_location_id)
            if key in location_counts:
                location_counts[key]["selected_len"] += 1

        candidates = list(
            AuditCandidate.objects.filter(
                plan=plan_ref,
                part_number_snapshot__in=part_reasons,
            )
        )
        candidates_to_update = []
        for candidate in candidates:
            key = (candidate.part_number_snapshot, candidate.sap_location_id)
            if key not in location_counts:
                continue
            counts = location_counts[key]
            candidate.selected_records = counts["selected_len"]
            candidate.coverage_pct = counts["selected_len"] / counts["record_len"] * 100
            candidate.updated_by = curr_user
            candidate.selection_reason = part_reasons[candidate.part_number_snapshot] if counts["selected_len"] else ""
            candidates_to_update.append(candidate)
        AuditCandidate.objects.bulk_update(
            candidates_to_update,
            ["selected_records", "coverage_pct", "updated_by", "selection_reason"],
        )

    # condition 0: Audit records less than plan_ref.target_count
    # Select All parts
    if len(audit_records) < plan_ref.target_count:
        audit_record_set.update(selected=True)
        update_candidates(
            {part_number: "Top 80% Value" for part_number in audit_record_dict},
            audit_records,
        )
        return len(audit_records), True

    # first_round
    # Todo: audit_records_dict should only have top 80% candidates per part number from here
    top_80_real = len(audit_record_dict) * 0.8
    top_80_audit_record_dict = {}
    i = 0
    for part_number, data in audit_record_dict.items():
        if i >= top_80_real:
            break
        top_80_audit_record_dict[part_number] = data
        i += 1
    selected_records = []
    for data in top_80_audit_record_dict.values():
        if data["record_len"]:
            selected_records.append(data["records"][0])
            data["selected_len"] += 1
    # Condition 1: After 1st round, selected records exceed top_80_target
    if len(selected_records) >= top_80_target:
        for record in selected_records:
            record.selected = True
        AuditRecord.objects.bulk_update(selected_records, ["selected"])
        top_80_part_numbers = {part_number for part_number in list(top_80_audit_record_dict)[:top_80_target]}
        part_reasons = {}
        for part_number, record in top_80_audit_record_dict.items():
            part_reasons[part_number] = "Top 80% Value" if part_number in top_80_part_numbers else "Top 80% Value (Over Selected)"
        update_candidates(part_reasons, selected_records)
        return len(selected_records), False

    # Condition 2: After 1st round, selected records are less than top_80_target, only select those map price exceeding the plan's map limit
    remaining_capacity = top_80_target - len(selected_records)
    # while we have remaining capacity, keep selecting records with map price exceeding the plan's map limit
    while remaining_capacity > 0:
        any_selected = False
        for part_number, data in top_80_audit_record_dict.items():
            if remaining_capacity <= 0:
                break
            if data["selected_len"] < data["record_len"] and data["map_price"] > plan_ref.map_limit:
                selected_records.append(data["records"][data["selected_len"]])
                data["selected_len"] += 1
                remaining_capacity -= 1
                any_selected = True
        if not any_selected:
            break

    for record in selected_records:
        record.selected = True
    AuditRecord.objects.bulk_update(selected_records, ["selected"])
    part_reasons = {}
    for part_number in list(top_80_audit_record_dict):
        part_reasons[part_number] = "Top 80% Value"
    update_candidates(part_reasons, selected_records)

    return len(selected_records), False


def generate_top_variance_candidates(plan_ref, top_variance_target, curr_user):
    candidate_set = (
        eligible_audit_candidates(
            AuditCandidate.objects.filter(plan=plan_ref, records__selected=False, map_price__gt=plan_ref.map_limit)
        )
        .distinct()
        .order_by("-abs_variance")
    )

    if not candidate_set or not top_variance_target > 0:
        return 0

    variance_count_real = sum(item.unselected_count_records for item in candidate_set)
    variance_set = []

    # Select candidates until reaching top_variance_target
    temp_sum = 0
    partial_selected = None
    partial_count = 0
    for item in candidate_set:
        if temp_sum >= top_variance_target:
            break
        partial_count = min(item.unselected_count_records, top_variance_target - temp_sum)
        variance_set.append(item)
        temp_sum += partial_count
        item.selected_records += partial_count
        item.coverage_pct = 100

        partial_selected = item
        item.selection_reason += " High Abs Variance"
        item.selection_reason = item.selection_reason.strip()
        item.updated_by = curr_user

    variance_count_real = temp_sum
    variance_set.remove(partial_selected)
    AuditCandidate.objects.bulk_update(variance_set, ["selected_records", "selection_reason", "updated_by", "coverage_pct"])
    # Batch update selected records

    AuditRecord.objects.filter(plan=plan_ref, candidate__in=variance_set).update(selected=True)

    # Handle the last petentially partially selected candidate
    update_set = AuditRecord.objects.filter(candidate=partial_selected, selected=False).order_by("-count_quantity_snapshot")[
        :partial_count
    ]
    for record in update_set:
        record.selected = True
    AuditRecord.objects.bulk_update(update_set, ["selected"])
    selected_count = AuditRecord.objects.filter(candidate=partial_selected, selected=True).count()
    partial_selected.coverage_pct = selected_count / partial_selected.count_records * 100
    partial_selected.save()

    return variance_count_real


def generate_top_map_candidates(plan_ref, top_map_target, curr_user):
    candidate_set = (
        eligible_audit_candidates(AuditCandidate.objects.filter(plan=plan_ref, records__selected=False))
        .distinct()
        .order_by("-map_price")
    )

    if not candidate_set or not top_map_target > 0:
        return 0

    map_count_real = sum(item.unselected_count_records for item in candidate_set)
    map_set = []

    # Select candidates until reaching top_map_target
    temp_sum = 0
    partial_selected = None
    partial_count = 0
    for item in candidate_set:
        if temp_sum >= top_map_target:
            break
        partial_count = min(item.unselected_count_records, top_map_target - temp_sum)
        item.selected_records += partial_count
        map_set.append(item)
        temp_sum += partial_count
        partial_selected = item
        item.coverage_pct = 100
        item.selection_reason += " High Value"
        item.selection_reason = item.selection_reason.strip()
        item.updated_by = curr_user
    map_count_real = temp_sum
    map_set.remove(partial_selected)
    AuditCandidate.objects.bulk_update(map_set, ["selected_records", "selection_reason", "updated_by", "coverage_pct"])

    AuditRecord.objects.filter(plan=plan_ref, candidate__in=map_set).update(selected=True)

    # Handle the last petentially partially selected candidate
    update_set = AuditRecord.objects.filter(candidate=partial_selected, selected=False).order_by("-count_quantity_snapshot")[
        :partial_count
    ]
    for record in update_set:
        record.selected = True
    AuditRecord.objects.bulk_update(update_set, ["selected"])
    selected_count = AuditRecord.objects.filter(candidate=partial_selected, selected=True).count()
    partial_selected.coverage_pct = selected_count / partial_selected.count_records * 100
    partial_selected.save()
    return map_count_real
