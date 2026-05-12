from django.contrib import admin
from .models import Service


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ['title', 'owner', 'taxonomy', 'price_type', 'rate', 'is_active', 'created_at']
    list_filter = ['price_type', 'is_active', 'created_at']
    search_fields = ['title', 'description']
