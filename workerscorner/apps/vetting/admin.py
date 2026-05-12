"""
Admin configuration for the Vetting app.
"""

from django.contrib import admin

from .models import RelocationRequest, VettingRecord


@admin.register(VettingRecord)
class VettingRecordAdmin(admin.ModelAdmin):
    """Admin configuration for the VettingRecord model."""

    list_display = [
        'subject_user', 'reviewer_user', 'subject_role',
        'decision', 'reviewed_at', 'created_at',
    ]
    list_filter = [
        'decision', 'subject_role', 'reviewer_role',
        'created_at', 'reviewed_at',
    ]
    search_fields = [
        'subject_user__email', 'reviewer_user__email',
        'reason',
    ]
    readonly_fields = ['id', 'created_at', 'updated_at']
    date_hierarchy = 'created_at'


@admin.register(RelocationRequest)
class RelocationRequestAdmin(admin.ModelAdmin):
    """Admin configuration for the RelocationRequest model."""

    list_display = [
        'individual', 'current_provider', 'requested_provider',
        'status', 'requested_at', 'resolved_at',
    ]
    list_filter = [
        'status', 'requested_at', 'resolved_at',
    ]
    search_fields = [
        'individual__email', 'current_provider__email',
        'requested_provider__email', 'admin_notes',
    ]
    readonly_fields = ['id', 'requested_at']
    date_hierarchy = 'requested_at'
