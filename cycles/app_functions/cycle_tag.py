from django.db import transaction

from count.models import CycleTagDetail


@transaction.atomic
def create_tag_range_detail(tag_range):
    CycleTagDetail.objects.filter(tag_range=tag_range).delete()
    create_tag_range_details([tag_range])


@transaction.atomic
def create_tag_range_details(tag_ranges):
    batch = []
    for tag_range in tag_ranges:
        for tag_number in range(int(tag_range.start_number), int(tag_range.end_number) + 1):
            batch.append(CycleTagDetail(tag_range_id=tag_range.pk, tag_number=tag_number, is_counted=False))
            if len(batch) == 1000:
                CycleTagDetail.objects.bulk_create(batch, batch_size=1000)
                batch = []
    if batch:
        CycleTagDetail.objects.bulk_create(batch, batch_size=1000)
