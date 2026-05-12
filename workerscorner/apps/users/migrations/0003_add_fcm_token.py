"""
Add FCM token field to User model for push notifications.
"""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0002_notification'),
    ]

    operations = [
        migrations.AddField(
            model_name='user',
            name='fcm_token',
            field=models.CharField(
                max_length=500,
                blank=True,
                null=True,
                db_index=True,
                help_text='Firebase Cloud Messaging registration token for push notifications.',
            ),
        ),
    ]
