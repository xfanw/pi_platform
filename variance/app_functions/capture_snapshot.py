from django.db import connection
from django.db.models import Case, CharField, Exists, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Cast, JSONObject

from audit.models import AuditCorrection
from variance.models import CaptureCountRecord, CaptureStagedRow, CaptureVarianceLine, PostBatchLine, VarianceResolution

BATCH_SIZE = 1000


def _variance_rows(variances):
    first_resolution = VarianceResolution.objects.filter(variance_id=OuterRef("pk")).order_by("pk")
    latest_posted = PostBatchLine.objects.filter(variance_id=OuterRef("pk"), batch__status="Posted").order_by("-id")
    return variances.annotate(
        capture_resolution_reason=Subquery(first_resolution.values("reason")[:1]),
        capture_document_number=Subquery(latest_posted.values("batch__sap_document_number")[:1]),
    )


def _count_rows(counts):
    corrections = AuditCorrection.objects.filter(count_record_id=OuterRef("pk")).order_by("-id")
    return counts.annotate(
        capture_has_correction=Exists(corrections),
        capture_original_part_number=Subquery(corrections.values("original_part__part_number")[:1]),
    )


def create_capture_details(capture, variances, counts):
    variance_rows = _variance_rows(variances.select_related("part", "sap_location"))
    batch = []
    for item in variance_rows.iterator(chunk_size=BATCH_SIZE):
        batch.append(
            CaptureVarianceLine(
                capture=capture,
                variance=item,
                source_part=item.part,
                source_sap_location=item.sap_location,
                part_number=item.part.part_number,
                description=item.part.description,
                business_unit=item.part.business_unit,
                sap_location=item.sap_code,
                inventory_type="CS" if item.is_cs else "TK",
                department=item.sap_location.department if item.sap_location else "",
                moving_average_price=item.map_price,
                book_quantity=item.sap_quantity,
                book_value=item.sap_quantity * item.map_price if not item.is_cs else 0,
                count_quantity=item.count_quantity,
                count_value=item.count_quantity * item.map_price if not item.is_cs else 0,
                variance_quantity=item.variance_quantity,
                variance_value=item.variance_value,
                quantity_accuracy=(
                    abs(min(item.sap_quantity, item.count_quantity)) / max(item.sap_quantity, item.count_quantity) * 100
                    if item.sap_quantity
                    else 0 if item.count_quantity else 100
                ),
                resolution_status=item.status,
                resolution_reason=item.capture_resolution_reason or "",
                sap_document_number=item.capture_document_number or "",
            )
        )
        if len(batch) >= BATCH_SIZE:
            CaptureVarianceLine.objects.bulk_create(batch, batch_size=BATCH_SIZE)
            batch.clear()
    if batch:
        CaptureVarianceLine.objects.bulk_create(batch, batch_size=BATCH_SIZE)

    count_rows = _count_rows(counts.select_related("part", "sap_location", "physical_location", "sub_location", "entered_by"))
    batch = []
    for item in count_rows.iterator(chunk_size=BATCH_SIZE):
        if item.entered_at is None:
            raise ValueError(f"Count record {item.pk} has no entered time.")
        if item.entered_by_id is None:
            raise ValueError(f"Count record {item.pk} has no entered user.")
        if item.capture_has_correction and item.capture_original_part_number is None:
            raise ValueError(f"Count record {item.pk} has a correction without an original P/N.")
        batch.append(
            CaptureCountRecord(
                capture=capture,
                source_count_record=item,
                source_part=item.part,
                source_sap_location=item.sap_location,
                source=item.source,
                sap_location=item.sap_location.code,
                physical_location=item.physical_location.name if item.physical_location else "",
                sub_location=item.sub_location.name if item.sub_location else "",
                tag_number=item.tag_number,
                original_part_number=item.capture_original_part_number if item.capture_has_correction else item.part.part_number,
                effective_part_number=item.part.part_number,
                description=item.part.description,
                original_quantity=item.initial_quantity,
                effective_quantity=item.quantity,
                counter_name=item.counter_name,
                entered_by=str(item.entered_by),
                entered_at=item.entered_at,
                accepted_at=item.accepted_at,
                has_applied_correction=item.capture_has_correction,
            )
        )
        if len(batch) >= BATCH_SIZE:
            CaptureCountRecord.objects.bulk_create(batch, batch_size=BATCH_SIZE)
            batch.clear()
    if batch:
        CaptureCountRecord.objects.bulk_create(batch, batch_size=BATCH_SIZE)


def _stage_rows(capture, kind, queryset):
    sql, params = queryset.query.sql_with_params()
    table = connection.ops.quote_name(CaptureStagedRow._meta.db_table)
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO {table} (capture_id, kind, payload) SELECT %s, %s, snapshot.* FROM ({sql}) AS snapshot",
            (capture.pk, kind, *params),
        )


def stage_capture_details(capture, variances, counts):
    missing_location = variances.filter(sap_location__isnull=True).values_list("pk", flat=True).first()
    if missing_location is not None:
        raise ValueError(f"Variance {missing_location} has no SAP location.")
    invalid_accuracy = variances.filter(sap_quantity__lt=0, count_quantity=0).values_list("pk", flat=True).first()
    if invalid_accuracy is not None:
        raise ValueError(f"Variance {invalid_accuracy} has quantities that cannot produce an accuracy.")

    variance_rows = _variance_rows(variances).annotate(
        capture_payload=JSONObject(
            variance_id="pk",
            part_id="part_id",
            location_id="sap_location_id",
            part_number="part__part_number",
            description="part__description",
            business_unit="part__business_unit",
            sap_location="sap_code",
            inventory_type=Case(
                When(is_cs=True, then=Value("CS")), default=Value("TK"), output_field=CharField()
            ),
            department="sap_location__department",
            map_price=Cast("map_price", CharField()),
            book_quantity=Cast("sap_quantity", CharField()),
            count_quantity=Cast("count_quantity", CharField()),
            variance_quantity=Cast("variance_quantity", CharField()),
            variance_value=Cast("variance_value", CharField()),
            resolution_status="status",
            resolution_reason="capture_resolution_reason",
            document_number="capture_document_number",
        )
    ).values("capture_payload")
    _stage_rows(capture, "VARIANCE", variance_rows)

    count_rows = _count_rows(counts)
    invalid_count = count_rows.filter(
        Q(entered_at__isnull=True)
        | Q(entered_by__isnull=True)
        | Q(capture_has_correction=True, capture_original_part_number__isnull=True)
    ).values("pk", "entered_at", "entered_by_id", "capture_has_correction", "capture_original_part_number").first()
    if invalid_count:
        if invalid_count["entered_at"] is None:
            raise ValueError(f"Count record {invalid_count['pk']} has no entered time.")
        if invalid_count["entered_by_id"] is None:
            raise ValueError(f"Count record {invalid_count['pk']} has no entered user.")
        raise ValueError(f"Count record {invalid_count['pk']} has a correction without an original P/N.")
    count_rows = count_rows.annotate(
        capture_payload=JSONObject(
            count_id="pk",
            part_id="part_id",
            location_id="sap_location_id",
            source="source",
            sap_location="sap_location__code",
            physical_location="physical_location__name",
            sub_location="sub_location__name",
            tag_number="tag_number",
            original_part_number="capture_original_part_number",
            part_number="part__part_number",
            description="part__description",
            original_quantity=Cast("initial_quantity", CharField()),
            quantity=Cast("quantity", CharField()),
            counter_name="counter_name",
            entered_by="entered_by__username",
            entered_at="entered_at",
            accepted_at="accepted_at",
            has_correction="capture_has_correction",
        )
    ).values("capture_payload")
    _stage_rows(capture, "COUNT", count_rows)
