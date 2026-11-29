from audit.app_urls.plan import urlpatterns as plan_urlpatterns
from audit.app_urls.result import urlpatterns as result_urlpatterns

app_name = "audit"

urlpatterns = plan_urlpatterns + result_urlpatterns
