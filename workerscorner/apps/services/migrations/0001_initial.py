from django.db import migrations, models
import django.contrib.gis.db.models.fields
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):

    initial = True

    dependencies = [
        ('taxonomy', '0001_initial'),
        ('users', '0001_initial'),
    ]

    operations = [
        migrations.CreateModel(
            name='Service',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, help_text='Unique identifier for the service.', primary_key=True, serialize=False)),
                ('title', models.CharField(help_text='Service title.', max_length=200)),
                ('description', models.TextField(blank=True, help_text='Detailed service description.')),
                ('price_type', models.CharField(choices=[('HOURLY', 'Hourly'), ('DAILY', 'Daily'), ('WEEKLY', 'Weekly'), ('MONTHLY', 'Monthly')], default='HOURLY', help_text='Pricing interval (Hourly/Daily/Weekly/Monthly).', max_length=20)),
                ('rate', models.DecimalField(decimal_places=2, help_text='Price rate per interval.', max_digits=10)),
                ('location', django.contrib.gis.db.models.fields.PointField(blank=True, geography=True, help_text='Service location (longitude, latitude).', null=True, srid=4326)),
                ('service_area_radius_km', models.PositiveIntegerField(default=10, help_text='Service area radius in kilometers.')),
                ('is_active', models.BooleanField(db_index=True, default=True, help_text='Whether the service is currently available.')),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('owner', models.ForeignKey(help_text='Provider or Individual offering this service.', on_delete=django.db.models.deletion.CASCADE, related_name='services', to='users.user')),
                ('taxonomy', models.ForeignKey(help_text='Taxonomy classification for this service.', on_delete=django.db.models.deletion.PROTECT, related_name='services', to='taxonomy.taxonomy')),
            ],
            options={
                'verbose_name': 'service',
                'verbose_name_plural': 'services',
                'db_table': 'services',
                'ordering': ['-created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='service',
            index=models.Index(fields=['owner', 'is_active'], name='services_owne_5c57c0_idx'),
        ),
        migrations.AddIndex(
            model_name='service',
            index=models.Index(fields=['taxonomy', 'is_active'], name='services_taxo_e2e5e2_idx'),
        ),
    ]
