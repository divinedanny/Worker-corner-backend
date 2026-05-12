"""
Migration for enhanced VettingRecord fields and RelocationRequest updates.
"""

from django.conf import settings
import django.contrib.gis.db.models.fields
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('vetting', '0001_initial'),
    ]

    operations = [
        # Add new fields to VettingRecord
        migrations.AddField(
            model_name='vettingrecord',
            name='subject_role',
            field=models.CharField(
                choices=[('PROVIDER', 'Provider'), ('INDIVIDUAL', 'Individual')],
                default='PROVIDER',
                help_text='Role of the subject at the time of vetting.',
                max_length=20,
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='vettingrecord',
            name='reviewer_role',
            field=models.CharField(
                choices=[('ADMIN', 'Admin'), ('PROVIDER', 'Provider')],
                default='ADMIN',
                help_text='Role of the reviewer at the time of vetting.',
                max_length=20,
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='vettingrecord',
            name='documents_reviewed',
            field=models.JSONField(blank=True, default=list, help_text='List of document S3 keys that were reviewed.'),
        ),
        migrations.AddField(
            model_name='vettingrecord',
            name='reason',
            field=models.TextField(blank=True, default='', help_text='Rejection reason or review notes.'),
            preserve_default=False,
        ),
        # Rename notes to reason where needed (data migration handled separately if data exists)
        # We use reason as the primary field going forward; notes is kept for backward compat
        # but effectively deprecated in favor of 'reason'

        # Add indexes on VettingRecord
        migrations.AddIndex(
            model_name='vettingrecord',
            index=models.Index(fields=['subject_user', 'decision'], name='vetting_rec_subject_7c5e6b_idx'),
        ),
        migrations.AddIndex(
            model_name='vettingrecord',
            index=models.Index(fields=['reviewer_user', 'subject_role'], name='vetting_rec_reviewer_a1b2c3_idx'),
        ),

        # Update RelocationRequest - add new fields
        migrations.RenameField(
            model_name='relocationrequest',
            old_name='to_provider',
            new_name='requested_provider',
        ),
        migrations.RenameField(
            model_name='relocationrequest',
            old_name='from_provider',
            new_name='current_provider',
        ),
        migrations.AddField(
            model_name='relocationrequest',
            name='new_location_coords',
            field=django.contrib.gis.db.models.fields.PointField(
                blank=True,
                geography=True,
                help_text='New geographic location coordinates.',
                null=True,
                srid=4326,
            ),
        ),
        migrations.AddField(
            model_name='relocationrequest',
            name='proof_document_url',
            field=models.CharField(blank=True, help_text='S3 key to uploaded proof document for relocation.', max_length=500, null=True),
        ),
        migrations.AddField(
            model_name='relocationrequest',
            name='admin_notes',
            field=models.TextField(blank=True, default='', help_text='Admin review notes.'),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='relocationrequest',
            name='resolved_at',
            field=models.DateTimeField(blank=True, help_text='When the request was resolved.', null=True),
        ),
        migrations.AddField(
            model_name='relocationrequest',
            name='requested_at',
            field=models.DateTimeField(auto_now_add=True, default=None),
            preserve_default=False,
        ),

        # Update status field choices for RelocationRequest
        migrations.AlterField(
            model_name='relocationrequest',
            name='status',
            field=models.CharField(
                choices=[('PENDING_ADMIN', 'Pending Admin Approval'), ('APPROVED', 'Approved'), ('REJECTED', 'Rejected')],
                default='PENDING_ADMIN',
                help_text='Approval status of the relocation request.',
                max_length=20,
            ),
        ),

        # Add unique constraint for pending relocations
        migrations.AddConstraint(
            model_name='relocationrequest',
            constraint=models.UniqueConstraint(
                condition=models.Q(status='PENDING_ADMIN'),
                fields=('individual', 'status'),
                name='unique_pending_relocation_per_individual',
            ),
        ),

        # Rename reviewed_by to a clearer field if needed
        # Keep reviewed_by as is since it's used by existing views
    ]
