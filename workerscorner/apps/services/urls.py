from django.urls import path

from .views import (
    MyServicesView,
    ReviewCreateView,
    ServiceDetailView,
    ServiceListCreateView,
)

urlpatterns = [
    path('', ServiceListCreateView.as_view(), name='service-list-create'),
    path('my-services/', MyServicesView.as_view(), name='service-my-services'),
    path('reviews/', ReviewCreateView.as_view(), name='service-review-create'),
    path('<str:pk>/', ServiceDetailView.as_view(), name='service-detail'),
]
