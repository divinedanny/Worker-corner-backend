from django.db import migrations, models
import uuid


class Migration(migrations.Migration):

    initial = True

    dependencies = [
    ]

    operations = [
        migrations.CreateModel(
            name='Taxonomy',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, help_text='Unique identifier for the taxonomy entry.', primary_key=True, serialize=False)),
                ('classification', models.CharField(choices=[('TERTIARY', 'Tertiary'), ('SECONDARY', 'Secondary'), ('PRIMARY', 'Primary')], db_index=True, help_text='Business classification tier (Tertiary/Secondary/Primary).', max_length=20)),
                ('industry_type', models.CharField(db_index=True, help_text='Industry category (e.g., Construction, Healthcare).', max_length=100)),
                ('profession_skill', models.CharField(db_index=True, help_text='Specific profession or skill within the industry.', max_length=150)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
            ],
            options={
                'verbose_name': 'taxonomy',
                'verbose_name_plural': 'taxonomies',
                'db_table': 'taxonomy',
                'ordering': ['classification', 'industry_type', 'profession_skill'],
            },
        ),
        migrations.AddIndex(
            model_name='taxonomy',
            index=models.Index(fields=['classification', 'industry_type'], name='taxonomy_classi_6c8f0a_idx'),
        ),
        migrations.AddIndex(
            model_name='taxonomy',
            index=models.Index(fields=['classification', 'industry_type', 'profession_skill'], name='taxonomy_classi_7a3e7a_idx'),
        ),
        migrations.AddConstraint(
            model_name='taxonomy',
            constraint=models.UniqueConstraint(fields=('classification', 'industry_type', 'profession_skill'), name='unique_taxonomy_entry'),
        ),
    ]
