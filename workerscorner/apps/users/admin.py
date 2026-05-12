"""
Admin configuration for the Users app.
"""

from django.contrib import admin

from .models import Notification, User


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    """Admin configuration for the User model."""

    list_display = [
        'email', 'full_name', 'role', 'classification',
        'vetting_status', 'profile_complete', 'provider_id',
        'outstanding_balance', 'is_active', 'created_at',
    ]
    list_filter = [
        'role', 'classification', 'vetting_status',
        'profile_complete', 'is_active', 'is_staff',
    ]
    search_fields = ['email', 'first_name', 'last_name', 'phone']
    readonly_fields = ['id', 'created_at', 'updated_at']
    date_hierarchy = 'created_at'


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    """Admin configuration for the Notification model."""

    list_display = [
        'title', 'user', 'notification_type', 'is_read', 'created_at',
    ]
    list_filter = ['notification_type', 'is_read', 'created_at']
    search_fields = ['title', 'message', 'user__email']
    readonly_fields = ['id', 'created_at']
