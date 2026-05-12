from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('bookings', '0001_initial'),
        ('users', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='Transaction',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('stripe_payment_intent_id', models.CharField(blank=True, db_index=True, help_text='Stripe PaymentIntent ID.', max_length=255)),
                ('transaction_type', models.CharField(choices=[('ESCROW_HOLD', 'Escrow Hold'), ('ESCROW_RELEASE', 'Escrow Release'), ('SETTLEMENT', 'Settlement'), ('DEBT_PAYMENT', 'Debt Payment'), ('PAYOUT', 'Payout'), ('REFUND', 'Refund'), ('CANCELLATION_FEE', 'Cancellation Fee')], help_text='Type of transaction.', max_length=30)),
                ('status', models.CharField(choices=[('PENDING', 'Pending'), ('COMPLETED', 'Completed'), ('FAILED', 'Failed'), ('REFUNDED', 'Refunded')], db_index=True, default='PENDING', max_length=20)),
                ('amount', models.DecimalField(decimal_places=2, help_text='Transaction amount.', max_digits=12)),
                ('currency', models.CharField(default='USD', help_text='ISO 4217 currency code.', max_length=3)),
                ('description', models.CharField(blank=True, help_text='Transaction description.', max_length=500)),
                ('metadata', models.JSONField(blank=True, default=dict, help_text='Additional transaction metadata.')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('booking', models.ForeignKey(blank=True, help_text='Related booking (if applicable).', null=True, on_delete=django.db.models.deletion.PROTECT, related_name='transactions', to='bookings.booking')),
                ('user', models.ForeignKey(help_text='User who initiated the transaction.', on_delete=django.db.models.deletion.PROTECT, related_name='transactions', to='users.user')),
            ],
            options={
                'verbose_name': 'transaction',
                'verbose_name_plural': 'transactions',
                'db_table': 'transactions',
                'ordering': ['-created_at'],
            },
        ),
        migrations.CreateModel(
            name='Payout',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('stripe_transfer_id', models.CharField(blank=True, db_index=True, max_length=255)),
                ('amount', models.DecimalField(decimal_places=2, max_digits=12)),
                ('currency', models.CharField(default='USD', max_length=3)),
                ('status', models.CharField(choices=[('PENDING', 'Pending'), ('COMPLETED', 'Completed'), ('FAILED', 'Failed'), ('REFUNDED', 'Refunded')], default='PENDING', max_length=20)),
                ('period_start', models.DateTimeField(help_text='Start of the earnings period.')),
                ('period_end', models.DateTimeField(help_text='End of the earnings period.')),
                ('description', models.CharField(blank=True, max_length=500)),
                ('metadata', models.JSONField(blank=True, default=dict)),
                ('completed_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('recipient', models.ForeignKey(help_text='Talent receiving the payout.', limit_choices_to={'role__in': ['PROVIDER', 'INDIVIDUAL']}, on_delete=django.db.models.deletion.PROTECT, related_name='payouts', to='users.user')),
            ],
            options={
                'verbose_name': 'payout',
                'verbose_name_plural': 'payouts',
                'db_table': 'payouts',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='transaction',
            index=models.Index(fields=['user', 'transaction_type', 'status'], name='transactio_user_id_f7f5f8_idx'),
        ),
    ]
