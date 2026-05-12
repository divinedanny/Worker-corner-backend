"""
WorkersCorner URL Configuration.

This module defines the root URL routing for the WorkersCorner platform,
including Swagger/OpenAPI documentation at the root endpoint.
"""

from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from drf_yasg.views import get_schema_view
from drf_yasg import openapi
from rest_framework.permissions import AllowAny

from apps.users.health import health_check

schema_view = get_schema_view(
    openapi.Info(
        title="WorkersCorner API",
        default_version='v1',
        description="Multi-tiered service marketplace API",
        terms_of_service="https://workerscorner.com/terms/",
        contact=openapi.Contact(email="api@workerscorner.com"),
        license=openapi.License(name="Private"),
    ),
    public=True,
    permission_classes=[AllowAny],
)

urlpatterns = [
    # Admin
    path('admin/', admin.site.urls),

    # API v1 routes
    path('api/v1/auth/', include('apps.users.urls')),
    path('api/v1/users/', include('apps.users.user_urls')),
    path('api/v1/taxonomy/', include('apps.taxonomy.urls')),
    path('api/v1/vetting/', include('apps.vetting.urls')),
    path('api/v1/services/', include('apps.services.urls')),
    path('api/v1/bookings/', include('apps.bookings.urls')),
    path('api/v1/payments/', include('apps.payments.urls')),
    path('api/v1/chat/', include('apps.chat.urls')),

    # Swagger / OpenAPI documentation
    path('', schema_view.with_ui('swagger', cache_timeout=0), name='schema-swagger-ui'),
    path('redoc/', schema_view.with_ui('redoc', cache_timeout=0), name='schema-redoc'),
    path('swagger.json', schema_view.without_ui(cache_timeout=0), name='schema-json'),
    path('swagger.yaml', schema_view.without_ui(cache_timeout=0), name='schema-yaml'),

    # Health check endpoint (for load balancers / container orchestration)
    path('health/', health_check, name='health-check'),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)