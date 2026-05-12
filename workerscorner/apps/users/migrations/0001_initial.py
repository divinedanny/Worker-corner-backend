# Generated initial migration for Users app

from django.contrib.gis.db import models as gis_models
from django.db import migrations, models
import django.contrib.gis.db.models.fields
import uuid


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.CreateModel(
            name='User',
            fields=[
                ('password', models.CharField(max_length=128, verbose_name='password')),
                ('last_login', models.DateTimeField(blank=True, null=True, verbose_name='last login')),
                ('is_superuser', models.BooleanField(default=False, help_text='Designates that this user has all permissions without explicitly assigning them.', verbose_name='superuser status')),
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, help_text='Unique identifier for the user.', primary_key=True, serialize=False)),
                ('email', models.EmailField(db_index=True, help_text='Email address used for login.', max_length=254, unique=True)),
                ('first_name', models.CharField(blank=True, help_text='First name of the user.', max_length=150)),
                ('last_name', models.CharField(blank=True, help_text='Last name of the user.', max_length=150)),
                ('phone', models.CharField(blank=True, help_text='Phone number with country code.', max_length=30)),
                ('role', models.CharField(choices=[('ADMIN', 'Admin'), ('PROVIDER', 'Provider'), ('INDIVIDUAL', 'Individual'), ('CUSTOMER', 'Customer')], db_index=True, default='CUSTOMER', help_text='User role in the marketplace.', max_length=20)),
                ('classification', models.CharField(blank=True, choices=[('TERTIARY', 'Tertiary'), ('SECONDARY', 'Secondary'), ('PRIMARY', 'Primary')], db_index=True, help_text='Business classification tier (Tertiary/Secondary/Primary).', max_length=20, null=True)),
                ('vetting_status', models.CharField(choices=[('PENDING', 'Pending'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected'), ('INCOMPLETE', 'Incomplete')], db_index=True, default='INCOMPLETE', help_text='Current vetting status in approval workflow.', max_length=20)),
                ('outstanding_balance', models.DecimalField(decimal_places=2, default=0, help_text='Outstanding balance due (e.g., cancellation fees).', max_digits=12)),
                ('location', django.contrib.gis.db.models.fields.PointField(blank=True, geography=True, help_text='Geographic location (longitude, latitude).', null=True, srid=4326)),
                ('bio', models.TextField(blank=True, help_text='User biography or business description.')),
                ('address', models.TextField(blank=True, help_text='Physical address.')),
                ('profile_image', models.ImageField(blank=True, help_text='Profile image or logo.', null=True, upload_to='profiles/%Y/%m/')),
                ('identity_document_url', models.URLField(blank=True, help_text='URL to uploaded identity document (S3 pre-signed).', null=True)),
                ('certification_urls', models.JSONField(blank=True, default=list, help_text='List of certification document URLs.')),
                ('profile_complete', models.BooleanField(default=False, help_text='Whether the profile has been completed.')),
                ('is_staff', models.BooleanField(default=False, help_text='Designates whether the user can log into the admin site.', verbose_name='staff status')),
                ('is_active', models.BooleanField(default=True, help_text='Designates whether this user should be treated as active.', verbose_name='active')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('groups', models.ManyToManyField(blank=True, help_text='The groups this user belongs to. A user will get all permissions granted to each of their groups.', related_name='user_set', related_query_name='user', to='auth.group', verbose_name='groups')),
                ('user_permissions', models.ManyToManyField(blank=True, help_text='Specific permissions for this user.', related_name='user_set', related_query_name='user', to='auth.permission', verbose_name='user permissions')),
                ('provider_id', models.ForeignKey(blank=True, help_text='Provider that this individual belongs to (for PRIMARY classification).', limit_choices_to={'role': 'PROVIDER'}, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='linked_individuals', to='users.user')),
            ],
            options={
                'verbose_name': 'user',
                'verbose_name_plural': 'users',
                'db_table': 'users',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='user',
            index=models.Index(fields=['role', 'vetting_status'], name='users_user_role_2c6c37_idx'),
        ),
        migrations.AddIndex(
            model_name='user',
            index=models.Index(fields=['classification', 'vetting_status'], name='users_user_classi_d5f217_idx'),
        ),
        migrations.AddIndex(
            model_name='user',
            index=models.Index(fields=['provider_id', 'vetting_status'], name='users_user_provid_28a3eb_idx'),
        ),
        migrations.AddIndex(
            model_name='user',
            index=models.Index(fields=['outstanding_balance'], name='users_user_outsta_65a32e_idx'),
        ),
    ]
