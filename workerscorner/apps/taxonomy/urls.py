"""
URL configuration for Taxonomy endpoints.
"""

from django.urls import path

from .views import TaxonomyDetailView, TaxonomyFlatListView, TaxonomyListView

urlpatterns = [
    path('', TaxonomyListView.as_view(), name='taxonomy-list'),
    path('flat/', TaxonomyFlatListView.as_view(), name='taxonomy-flat'),
    path('<str:pk>/', TaxonomyDetailView.as_view(), name='taxonomy-detail'),
]
