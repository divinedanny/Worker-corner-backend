from django.db import migrations, models
import django.contrib.gis.db.models.fields
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('services', '0001_initial'),
        ('users', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='Booking',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, help_text='Unique identifier for the booking.', primary_key=True, serialize=False)),
                ('status', models.CharField(choices=[('PENDING_ACCEPTANCE', 'Pending Acceptance'), ('ACCEPTED_AWAITING_PAYMENT', 'Accepted - Awaiting Payment'), ('PAID', 'Paid'), ('ON_THE_MOVE', 'On The Move'), ('ARRIVED', 'Arrived'), ('COMPLETED_WORKER', 'Completed - Worker Confirmed'), ('COMPLETED_CUSTOMER', 'Completed - Customer Confirmed'), ('FINALIZED', 'Finalized'), ('CANCELLED', 'Cancelled')], db_index=True, default='PENDING_ACCEPTANCE', help_text='Current booking status.', max_length=30)),
                ('duration', models.PositiveIntegerField(help_text='Duration value (e.g., 2 hours, 3 days).')),
                ('duration_type', models.CharField(choices=[('HOURLY', 'Hourly'), ('DAILY', 'Daily'), ('WEEKLY', 'Weekly'), ('MONTHLY', 'Monthly')], default='HOURLY', help_text='Duration unit matching service price_type.', max_length=20)),
                ('location_coords', django.contrib.gis.db.models.fields.PointField(geography=True, help_text='Service delivery location coordinates.', srid=4326)),
                ('location_address', models.CharField(blank=True, help_text='Human-readable address for the service location.', max_length=500)),
                ('total_amount', models.DecimalField(decimal_places=2, help_text='Total booking amount including fees.', max_digits=12)),
                ('cancellation_fee', models.DecimalField(decimal_places=2, default=0, help_text='Cancellation fee applied (if any).', max_digits=12)),
                ('cancellation_reason', models.TextField(blank=True, help_text='Reason for cancellation.')),
                ('customer_confirmation_notes', models.TextField(blank=True, help_text='Notes from customer upon completion confirmation.')),
                ('worker_confirmation_notes', models.TextField(blank=True, help_text='Notes from worker upon completion confirmation.')),
                ('customer_rating', models.PositiveSmallIntegerField(blank=True, help_text='Customer rating (1-5).', null=True)),
                ('customer_review', models.TextField(blank=True, help_text='Customer review text.')),
                ('scheduled_time', models.DateTimeField(help_text='Scheduled start time for the service.')),
                ('started_at', models.DateTimeField(blank=True, help_text='When the worker started (ON_THE_MOVE).', null=True)),
                ('arrived_at', models.DateTimeField(blank=True, help_text='When the worker arrived.', null=True)),
                ('completed_at', models.DateTimeField(blank=True, help_text='When both parties confirmed completion.', null=True)),
                ('cancelled_at', models.DateTimeField(blank=True, help_text='When the booking was cancelled.', null=True)),
                ('customer_confirmed_at', models.DateTimeField(blank=True, null=True, help_text='When customer confirmed completion.')),
                ('worker_confirmed_at', models.DateTimeField(blank=True, null=True, help_text='When worker confirmed completion.')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('cancelled_by', models.ForeignKey(blank=True, help_text='User who cancelled the booking.', null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='cancelled_bookings', to='users.user')),
                ('customer', models.ForeignKey(help_text='Customer who booked the service.', on_delete=django.db.models.deletion.PROTECT, related_name='customer_bookings', to='users.user')),
                ('service', models.ForeignKey(help_text='The service being booked.', on_delete=django.db.models.deletion.PROTECT, related_name='bookings', to='services.service')),
                ('worker', models.ForeignKey(help_text='Provider or Individual performing the service.', limit_choices_to={'role__in': ['PROVIDER', 'INDIVIDUAL']}, on_delete=django.db.models.deletion.PROTECT, related_name='worker_bookings', to='users.user')),
            ],
            options={
                'verbose_name': 'booking',
                'verbose_name_plural': 'bookings',
                'db_table': 'bookings',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='booking',
            index=models.Index(fields=['customer', 'status'], name='bookings_custome_5d4e13_idx'),
        ),
        migrations.AddIndex(
            model_name='booking',
            index=models.Index(fields=['worker', 'status'], name='bookings_worker__a479c6_idx'),
        ),
        migrations.AddIndex(
            model_name='booking',
            index=models.Index(fields=['status', 'created_at'], name='bookings_status__c9a1d5_idx'),
        ),
        migrations.AddIndex(
            model_name='booking',
            index=models.Index(fields=['scheduled_time'], name='bookings_schedul_6f7b26_idx'),
        ),
    ]
