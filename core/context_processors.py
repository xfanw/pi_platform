from access_control.app_functions import active_plant_roles, available_plants, is_global_manager, is_plant_manager, my_sap_loc
from access_control.models import RoleAction
from core.models import Profile
from count.models import CountIntakeException
from cycles.models import PICycle
from variance.app_models.capture_models import PICapture


def get_basic_info(request):
    context = {}
    curr_user = request.user
    if not curr_user.is_authenticated:
        return context

    # 1. Get Plant Info
    plants = available_plants(curr_user)
    profile = Profile.objects.filter(user=curr_user).first()
    last_plant_code = profile.last_plant if profile else None

    plant = plants.filter(code=last_plant_code).first() if last_plant_code else None
    if plant is None:
        plant = plants.first()
        if plant:
            Profile.objects.update_or_create(user=curr_user, defaults={"last_plant": plant.code})

    context["portal_plants"] = plants
    context["plant_ref"] = plant
    context["portal_plant_code"] = plant.code if plant else None

    # 2. Get Role Info
    global_admin = is_global_manager(curr_user)
    context["is_global_admin"] = global_admin
    plant_admin = is_plant_manager(curr_user, plant)
    if global_admin:
        role_names = ["Global Admin"]
        curr_role = "Global Admin"
    else:
        role_names = list(active_plant_roles(curr_user, plant).values_list("role", flat=True))
        selected_role = request.session.get("selected_role_id")
        curr_role = selected_role if selected_role else role_names[0] if role_names else ""
    context["portal_role_names"] = role_names
    context["portal_curr_role"] = curr_role

    page_access_list = set(RoleAction.objects.filter(role__in=role_names).values_list("access_page", flat=True))
    context["page_access_list"] = page_access_list
    context["page_access_group"] = set(page.split(".", 1)[0] for page in page_access_list)
    context["active_cycle_can_modify_counts"] = False

    cycle = None
    if plant:
        cycle = PICycle.objects.filter(plant=plant, status="OPEN").first()
        last_closed = PICycle.objects.filter(plant=plant, status="CLOSED").order_by("-closed_at").first()
        context["portal_cycle_name"] = cycle.name if cycle else None
        context["portal_last_closed"] = last_closed.name if last_closed else None

    context["cycle_ref"] = cycle
    portal_pending_count = 0
    if cycle:
        count_ex_set = CountIntakeException.objects.filter(cycle=cycle)
        if count_ex_set:
            if not global_admin and not plant_admin:
                my_sap_list = my_sap_loc(curr_user, plant)
                count_ex_set = count_ex_set.filter(sap_location__code__in=my_sap_list)
            portal_pending_count = count_ex_set.filter(status="Pending").count()

        base_line_capture = PICapture.objects.filter(cycle=cycle, capture_type="BASELINE", processing_status="COMPLETE").first()
        context["active_cycle_can_modify_counts"] = False if base_line_capture else True

    # Pending Station Number
    context["portal_pending_count"] = portal_pending_count

    # pprint(context)
    return context
