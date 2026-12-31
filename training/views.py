from core._imports_for_views import *
from core.context_processors import get_basic_info

PERMISSION = "Training"


# Create your views here.
def training_view(request):
    curr_user = request.user
    context = get_basic_info(request)
    plant = context["plant_ref"]
    if not plant:
        messages.error(request, "No Plant is available in your approved scope.")
        return redirect("core:home")

    can_act, msg = check_permission(curr_user, plant, PERMISSION)
    if not can_act:
        messages.error(request, mark_safe(f"You do NOT have permission to view capture history. {msg}"))
        return redirect("core:home")

    can_manage, msg = check_permission(curr_user, plant, PERMISSION, True)
    context["can_manage"] = can_manage

    return render(request, "training/training_view.html", context)
