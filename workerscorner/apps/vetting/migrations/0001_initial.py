from django.db import migrations, models
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('users', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='RelocationRequest',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('status', models.CharField(choices=[('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected')], default='PENDING', help_text='Approval status.', max_length=20)),
                ('reason', models.TextField(blank=True, help_text='Reason for relocation request.')),
                ('reviewed_at', models.DateTimeField(blank=True, null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('from_provider', models.ForeignKey(help_text='Current provider.', limit_choices_to={'role': 'PROVIDER'}, on_delete=django.db.models.deletion.PROTECT, related_name='departing_individuals', to='users.user')),
                ('individual', models.ForeignKey(help_text='Individual requesting relocation.', limit_choices_to={'role': 'INDIVIDUAL'}, on_delete=django.db.models.deletion.CASCADE, related_name='relocation_requests', to='users.user')),
                ('reviewed_by', models.ForeignKey(blank=True, help_text='Admin who reviewed the request.', limit_choices_to={'role': 'ADMIN'}, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='reviewed_relocations', to='users.user')),
                ('to_provider', models.ForeignKey(help_text='Requested new provider.', limit_choices_to={'role': 'PROVIDER'}, on_delete=django.db.models.deletion.PROTECT, related_name='incoming_relocation_requests', to='users.user')),
            ],
            options={
                'verbose_name': 'relocation request',
                'verbose_name_plural': 'relocation requests',
                'db_table': 'relocation_requests',
                'ordering': ['-created_at'],
            },
        ),
        migrations.CreateModel(
            name='VettingRecord',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('decision', models.CharField(choices=[('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected')], default='PENDING', help_text='Vetting decision.', max_length=20)),
                ('notes', models.TextField(blank=True, help_text='Review notes or rejection reason.')),
                ('reviewed_at', models.DateTimeField(blank=True, null=True, help_text='When the review was completed.')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('reviewer', models.ForeignKey(help_text='Admin or Provider who conducted the review.', on_delete=django.db.models.deletion.PROTECT, related_name='reviews_conducted', to='users.user')),
                ('subject', models.ForeignKey(help_text='User being vetted.', on_delete=django.db.models.deletion.CASCADE, related_name='vetting_records', to='users.user')),
            ],
            options={
                'verbose_name': 'vetting record',
                'verbose_name_plural': 'vetting records',
                'db_table': 'vetting_records',
                'ordering': ['-created_at'],
            },
        ),
    ]
