from pathlib import Path
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.generic import RedirectView
from django.views.static import serve

PRF_DIR = Path(settings.BASE_DIR) / "prf"

def prf_app(request, arquivo=""):
    return serve(request, arquivo or "index.html", document_root=PRF_DIR)

urlpatterns = [
    path('admin/', admin.site.urls),
    path("prf/", include("prf.urls")),
    re_path(r"^prf/(?P<arquivo>.*)$", prf_app),
    path("angelus/", include("angelus.urls")),
    path('', include('dashboard.urls')),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)