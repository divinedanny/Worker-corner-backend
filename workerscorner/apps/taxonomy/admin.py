from django.contrib import admin
from .models import Taxonomy


@admin.register(Taxonomy)
class TaxonomyAdmin(admin.ModelAdmin):
    list_display = ['classification', 'industry_type', 'profession_skill']
    list_filter = ['classification', 'industry_type']
    search_fields = ['industry_type', 'profession_skill']
    ordering = ['classification', 'industry_type', 'profession_skill']
