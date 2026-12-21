import logging
from decimal import Decimal

from celery import shared_task
from django.db import transaction

from variance.models import CaptureCountRecord, CaptureStagedRow, CaptureVarianceLine, PICapture

logger = logging.getLogger(__name__)
BATCH_SIZE = 1000


def _variance_line(capture_id, row):
    book = Decimal(row["book_quantity"])
    count = Decimal(row["count_quantity"])
    price = Decimal(row["map_price"])
    inventory_type = "CS" if row["inventory_type"] in ("CONSIGNED", "CS") else "TK"
    return CaptureVarianceLine(
        capture_id=capture_id,
        variance_id=row["variance_id"],
        source_part_id=row["part_id"],
        source_sap_location_id=row["location_id"],
        part_number=row["part_number"],
        description=row["description"],
        business_unit=row["business_unit"],
        sap_location=row["sap_location"],
        inventory_type=inventory_type,
        department=row["department"] or "",
        moving_average_price=price,
        book_quantity=book,
        book_value=book * price if inventory_type == "TK" else 0,
        count_quantity=count,
        count_value=count * price if inventory_type == "TK" else 0,
        variance_quantity=Decimal(row["variance_quantity"]),
        variance_value=Decimal(row["variance_value"]),
        quantity_accuracy=abs(min(book, count)) / max(book, count) * 100 if book else 0 if count else 100,
        resolution_status=row["resolution_status"],
        resolution_reason=row["resolution_reason"] or "",
        sap_document_number=row["document_number"] or "",
    )


def _count_record(capture_id, row):
    if row["entered_at"] is None:
        raise ValueError(f"Count record {row['count_id']} has no entered time.")
    if row["entered_by"] is None:
        raise ValueError(f"Count record {row['count_id']} has no entered user.")
    if row["has_correction"] and row["original_part_number"] is None:
        raise ValueError(f"Count record {row['count_id']} has a correction without an original P/N.")
    return CaptureCountRecord(
        capture_id=capture_id,
        source_count_record_id=row["count_id"],
        source_part_id=row["part_id"],
        source_sap_location_id=row["location_id"],
        source=row["source"],
        sap_location=row["sap_location"],
        physical_location=row["physical_location"] or "",
        sub_location=row["sub_location"] or "",
        tag_number=row["tag_number"],
        original_part_number=row["original_part_number"] if row["has_correction"] else row["part_number"],
        effective_part_number=row["part_number"],
        description=row["description"],
        original_quantity=Decimal(row["original_quantity"]),
        effective_quantity=Decimal(row["quantity"]),
        counter_name=row["counter_name"],
        entered_by=row["entered_by"],
        entered_at=row["entered_at"],
        accepted_at=row["accepted_at"],
        has_applied_correction=row["has_correction"],
    )


@shared_task(acks_late=True, reject_on_worker_lost=True)
def build_capture_details(capture_id):
    try:
        with transaction.atomic():
            capture = PICapture.objects.select_for_update().get(pk=capture_id)
            if capture.processing_status != "PENDING":
                return
            for kind, model, make_row, expected in (
                ("VARIANCE", CaptureVarianceLine, _variance_line, capture.variance_line_count),
                ("COUNT", CaptureCountRecord, _count_record, capture.count_record_count),
            ):
                batch = []
                processed = 0
                rows = CaptureStagedRow.objects.filter(capture=capture, kind=kind).order_by("pk")
                for payload in rows.values_list("payload", flat=True).iterator(chunk_size=BATCH_SIZE):
                    batch.append(make_row(capture_id, payload))
                    processed += 1
                    if len(batch) == BATCH_SIZE:
                        model.objects.bulk_create(batch, batch_size=BATCH_SIZE)
                        batch.clear()
                if batch:
                    model.objects.bulk_create(batch, batch_size=BATCH_SIZE)
                if processed != expected:
                    raise ValueError(f"Capture {capture_id} has an incomplete {kind} snapshot.")
            CaptureStagedRow.objects.filter(capture=capture).delete()
            PICapture.objects.filter(pk=capture.pk).update(processing_status="COMPLETE")
    except Exception:
        logger.exception("Could not build capture %s", capture_id)
        PICapture.objects.filter(pk=capture_id, processing_status="PENDING").update(processing_status="FAILED")
        raise
