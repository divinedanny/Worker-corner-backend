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
            name='ChatThread',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('subject', models.CharField(blank=True, help_text='Optional subject/topic for the conversation.', max_length=255)),
                ('is_active', models.BooleanField(db_index=True, default=True)),
                ('last_message_at', models.DateTimeField(blank=True, db_index=True, help_text='Timestamp of the last message in the thread.', null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('booking', models.OneToOneField(blank=True, help_text='Optional booking linked to this conversation.', null=True, on_delete=django.db.models.deletion.CASCADE, related_name='chat_thread', to='bookings.booking')),
                ('created_by', models.ForeignKey(help_text='User who initiated the conversation.', on_delete=django.db.models.deletion.PROTECT, related_name='created_threads', to='users.user')),
                ('participants', models.ManyToManyField(help_text='Users in this conversation.', related_name='chat_threads', to='users.user')),
            ],
            options={
                'verbose_name': 'chat thread',
                'verbose_name_plural': 'chat threads',
                'db_table': 'chat_threads',
                'ordering': ['-last_message_at', '-created_at'],
            },
        ),
        migrations.CreateModel(
            name='ChatMessage',
            fields=[
                ('id', models.UUIDField(default=uuid.uuid4, editable=False, primary_key=True, serialize=False)),
                ('content', models.TextField(help_text='Message content.')),
                ('is_read', models.BooleanField(db_index=True, default=False, help_text='Whether the message has been read by all participants.')),
                ('read_at', models.DateTimeField(blank=True, help_text='When the message was first read.', null=True)),
                ('attachment_url', models.URLField(blank=True, help_text='Optional file attachment URL.', null=True)),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('sender', models.ForeignKey(help_text='User who sent the message.', on_delete=django.db.models.deletion.PROTECT, related_name='sent_messages', to='users.user')),
                ('thread', models.ForeignKey(help_text='The conversation thread this message belongs to.', on_delete=django.db.models.deletion.CASCADE, related_name='messages', to='chat.chatthread')),
            ],
            options={
                'verbose_name': 'chat message',
                'verbose_name_plural': 'chat messages',
                'db_table': 'chat_messages',
                'ordering': ['created_at'],
            },
        ),
        migrations.AddIndex(
            model_name='chatmessage',
            index=models.Index(fields=['thread', 'created_at'], name='chat_messag_thread__f6b9b9_idx'),
        ),
        migrations.AddIndex(
            model_name='chatmessage',
            index=models.Index(fields=['thread', 'is_read'], name='chat_messag_thread__c87d80_idx'),
        ),
    ]
