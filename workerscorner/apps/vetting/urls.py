from django.urls import path

from .views import (
    IndividualDecisionView,
    PendingIndividualsView,
    PendingProvidersView,
    PendingRelocationsView,
    ProviderDecisionView,
    RelocationDecisionView,
)

urlpatterns = [
    # Provider vetting (Admin only)
    path('providers/pending/', PendingProvidersView.as_view(), name='vetting-providers-pending'),
    path('providers/<uuid:pk>/decision/', ProviderDecisionView.as_view(), name='vetting-provider-decision'),

    # Individual vetting (Provider only)
    path('individuals/pending/', PendingIndividualsView.as_view(), name='vetting-individuals-pending'),
    path('individuals/<uuid:pk>/decision/', IndividualDecisionView.as_view(), name='vetting-individual-decision'),

    # Relocation requests (Admin only)
    path('relocations/pending/', PendingRelocationsView.as_view(), name='vetting-relocations-pending'),
    path('relocations/<uuid:pk>/decision/', RelocationDecisionView.as_view(), name='vetting-relocation-decision'),
]
