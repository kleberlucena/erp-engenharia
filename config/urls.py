from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

from miauzinho.admin import miau_admin

urlpatterns = [
    path('admin/', admin.site.urls),
    path("prf/", include("prf.urls")),
    path("angelus/", include("angelus.urls")),
    path("miauzinho/admin/", miau_admin.urls),
    path("miauzinho/", include("miauzinho.urls")),
    path('', include('dashboard.urls')),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)