from django.contrib import admin
from .models import ChatThread, ChatMessage


@admin.register(ChatThread)
class ChatThreadAdmin(admin.ModelAdmin):
    list_display = ['id', 'subject', 'is_active', 'last_message_at', 'created_at']
    list_filter = ['is_active', 'created_at']


@admin.register(ChatMessage)
class ChatMessageAdmin(admin.ModelAdmin):
    list_display = ['id', 'thread', 'sender', 'is_read', 'created_at']
    list_filter = ['is_read', 'created_at']
