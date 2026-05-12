from django.contrib import admin
from .models import Booking


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = [
        'id', 'customer', 'worker', 'service', 'status',
        'subtotal', 'platform_fee', 'total_amount', 'payout_amount',
        'scheduled_time', 'created_at',
    ]
    list_filter = [
        'status', 'duration_type', 'has_extra_charges',
        'created_at', 'updated_at',
    ]
    search_fields = [
        'location_address', 'customer__email', 'worker__email',
        'stripe_payment_intent_id',
    ]
    readonly_fields = [
        'id', 'created_at', 'updated_at',
        'finalized_at', 'cancelled_at', 'completed_at',
        'started_at', 'arrived_at',
    ]
    fieldsets = [
        ('Overview', {'fields': ['id', 'status', 'customer', 'worker', 'service']}),
        ('Financial', {'fields': [
            'subtotal', 'platform_fee', 'total_amount', 'payout_amount',
            'customer_tip', 'stripe_payment_intent_id',
        ]}),
        ('Duration & Location', {'fields': [
            'duration', 'duration_type', 'location_coords', 'location_address',
        ]}),
        ('Cancellation', {'fields': [
            'cancellation_fee', 'cancellation_reason', 'cancelled_by',
            'cancelled_at',
        ]}),
        ('Dual Confirmation', {'fields': [
            'worker_confirmed_at', 'customer_confirmed_at',
            'worker_confirmation_notes', 'customer_confirmation_notes',
            'customer_rating', 'customer_review',
        ]}),
        ('Timestamps', {'fields': [
            'scheduled_time', 'started_at', 'arrived_at',
            'completed_at', 'finalized_at', 'created_at', 'updated_at',
        ]}),
    ]
    ordering = ['-created_at']
