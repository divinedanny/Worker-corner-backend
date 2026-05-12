"""
Comprehensive tests for the Services app (Sprint 3).

Covers geospatial search, service CRUD, reviews, taxonomy caching,
AI profile generation, and business rule enforcement.
"""

import json
import uuid
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pytest
from django.conf import settings
from django.contrib.gis.geos import Point
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from apps.taxonomy.models import Classification as TaxonomyClassification
from apps.taxonomy.models import Taxonomy
from apps.users.models import Classification, User, UserRole, VettingStatus
from apps.users.authentication import get_custom_token

from .models import PriceType, Review, Service


class GeospatialSearchTests(TestCase):
    """Test cases for geospatial service search with PostGIS."""

    def setUp(self):
        """Set up test data with geo-located services."""
        self.client = APIClient()

        # Create taxonomy
        self.taxonomy = Taxonomy.objects.create(
            classification=TaxonomyClassification.PRIMARY,
            industry_type='Construction',
            profession_skill='Carpenter',
        )
        self.taxonomy_secondary = Taxonomy.objects.create(
            classification=TaxonomyClassification.SECONDARY,
            industry_type='Construction',
            profession_skill='Electrician',
        )
        self.taxonomy_tertiary = Taxonomy.objects.create(
            classification=TaxonomyClassification.TERTIARY,
            industry_type='Healthcare',
            profession_skill='Doctor',
        )

        # Create approved provider (NYC area)
        self.approved_provider = User.objects.create_user(
            email='approved-provider@test.com',
            password='SecurePass123!',
            first_name='Approved',
            last_name='Provider',
            role=UserRole.PROVIDER,
            classification=Classification.SECONDARY,
            vetting_status=VettingStatus.APPROVED,
            location=Point(-74.006, 40.7128, srid=4326),  # NYC
        )

        # Create approved individual nearby
        self.approved_individual = User.objects.create_user(
            email='approved-individual@test.com',
            password='SecurePass123!',
            first_name='Approved',
            last_name='Individual',
            role=UserRole.INDIVIDUAL,
            classification=Classification.PRIMARY,
            vetting_status=VettingStatus.APPROVED,
            location=Point(-74.01, 40.71, srid=4326),  # Near NYC
            provider_id=self.approved_provider,
        )

        # Create unapproved provider nearby
        self.unapproved_provider = User.objects.create_user(
            email='unapproved@test.com',
            password='SecurePass123!',
            first_name='Unapproved',
            last_name='Provider',
            role=UserRole.PROVIDER,
            classification=Classification.SECONDARY,
            vetting_status=VettingStatus.PENDING,
            location=Point(-74.005, 40.713, srid=4326),  # Very close to NYC
        )

        # Create far away approved provider
        self.far_provider = User.objects.create_user(
            email='far@test.com',
            password='SecurePass123!',
            first_name='Far',
            last_name='Provider',
            role=UserRole.PROVIDER,
            classification=Classification.SECONDARY,
            vetting_status=VettingStatus.APPROVED,
            location=Point(-118.2437, 34.0522, srid=4326),  # Los Angeles
        )

        # Create services
        self.nearby_service = Service.objects.create(
            owner=self.approved_provider,
            taxonomy=self.taxonomy,
            title='Carpentry Services',
            description='Quality carpentry work',
            price_type=PriceType.HOURLY,
            rate=Decimal('50.00'),
            location=Point(-74.006, 40.7128, srid=4326),
            is_active=True,
        )

        self.individual_service = Service.objects.create(
            owner=self.approved_individual,
            taxonomy=self.taxonomy_secondary,
            title='Electrical Work',
            description='Licensed electrical services',
            price_type=PriceType.DAILY,
            rate=Decimal('300.00'),
            location=Point(-74.01, 40.71, srid=4326),
            is_active=True,
        )

        self.unapproved_service = Service.objects.create(
            owner=self.unapproved_provider,
            taxonomy=self.taxonomy,
            title='Unapproved Carpentry',
            description='Should not appear in search',
            price_type=PriceType.HOURLY,
            rate=Decimal('40.00'),
            location=Point(-74.005, 40.713, srid=4326),
            is_active=True,
        )

        self.far_service = Service.objects.create(
            owner=self.far_provider,
            taxonomy=self.taxonomy_tertiary,
            title='Medical Consulting',
            description='Healthcare services',
            price_type=PriceType.HOURLY,
            rate=Decimal('200.00'),
            location=Point(-118.2437, 34.0522, srid=4326),
            is_active=True,
        )

        self.inactive_service = Service.objects.create(
            owner=self.approved_provider,
            taxonomy=self.taxonomy,
            title='Inactive Service',
            description='Should not appear',
            price_type=PriceType.HOURLY,
            rate=Decimal('25.00'),
            location=Point(-74.006, 40.7128, srid=4326),
            is_active=False,
        )

        # Create customer for search
        self.customer = User.objects.create_user(
            email='customer@test.com',
            password='SecurePass123!',
            first_name='Test',
            last_name='Customer',
            role=UserRole.CUSTOMER,
            vetting_status=VettingStatus.INCOMPLETE,
        )
        self.customer.profile_complete = True
        self.customer.save()

        self.token = get_custom_token(self.customer)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token['access']}")

    def tearDown(self):
        """Clear cache after each test."""
        cache.clear()

    def test_geospatial_search_finds_nearby_services(self):
        """Test that search finds services within radius."""
        response = self.client.get(
            '/api/v1/services/',
            {'lat': 40.7128, 'lng': -74.0060, 'radius_km': 10}
        )

        assert response.status_code == 200
        data = response.json()
        assert data['status'] == 'success'
        services = data['data']['services']

        # Should find nearby_service and individual_service
        service_ids = [s['id'] for s in services]
        assert str(self.nearby_service.id) in service_ids
        assert str(self.individual_service.id) in service_ids
        # Far service should not be found
        assert str(self.far_service.id) not in service_ids

    def test_geospatial_search_excludes_unapproved_providers(self):
        """Test that unapproved providers' services are excluded."""
        response = self.client.get(
            '/api/v1/services/',
            {'lat': 40.7128, 'lng': -74.0060, 'radius_km': 10}
        )

        assert response.status_code == 200
        data = response.json()
        services = data['data']['services']
        service_ids = [s['id'] for s in services]

        # Unapproved service must NOT appear
        assert str(self.unapproved_service.id) not in service_ids

    def test_geospatial_search_filters_by_industry(self):
        """Test industry_type filter."""
        # Create a service in different industry
        taxonomy_health = Taxonomy.objects.create(
            classification=TaxonomyClassification.TERTIARY,
            industry_type='Healthcare',
            profession_skill='Nurse',
        )
        health_provider = User.objects.create_user(
            email='health@test.com',
            password='SecurePass123!',
            first_name='Health',
            last_name='Provider',
            role=UserRole.PROVIDER,
            classification=Classification.TERTIARY,
            vetting_status=VettingStatus.APPROVED,
            location=Point(-74.008, 40.715, srid=4326),
        )
        Service.objects.create(
            owner=health_provider,
            taxonomy=taxonomy_health,
            title='Nursing Services',
            description='Professional nursing',
            price_type=PriceType.HOURLY,
            rate=Decimal('75.00'),
            location=Point(-74.008, 40.715, srid=4326),
            is_active=True,
        )

        response = self.client.get(
            '/api/v1/services/',
            {'lat': 40.7128, 'lng': -74.0060, 'radius_km': 10, 'industry_type': 'Construction'}
        )

        assert response.status_code == 200
        data = response.json()
        services = data['data']['services']

        # All returned services should be Construction
        for svc in services:
            assert svc['taxonomy']['industry_type'] == 'Construction'

    def test_geospatial_search_filters_by_classification(self):
        """Test classification filter."""
        response = self.client.get(
            '/api/v1/services/',
            {'lat': 40.7128, 'lng': -74.0060, 'radius_km': 10, 'classification': 'SECONDARY'}
        )

        assert response.status_code == 200
        data = response.json()
        services = data['data']['services']

        for svc in services:
            assert svc['owner']['classification'] == 'SECONDARY'

    def test_geospatial_search_filters_by_price_range(self):
        """Test min_rate and max_rate filters."""
        response = self.client.get(
            '/api/v1/services/',
            {'lat': 40.7128, 'lng': -74.0060, 'radius_km': 10, 'min_rate': '45.00', 'max_rate': '55.00'}
        )

        assert response.status_code == 200
        data = response.json()
        services = data['data']['services']

        for svc in services:
            rate = Decimal(svc['rate'])
            assert Decimal('45.00') <= rate <= Decimal('55.00')

    def test_geospatial_search_sorts_by_distance(self):
        """Test default distance-based sorting."""
        response = self.client.get(
            '/api/v1/services/',
            {'lat': 40.7128, 'lng': -74.0060, 'radius_km': 10, 'sort_by': 'distance'}
        )

        assert response.status_code == 200
        data = response.json()
        services = data['data']['services']

        if len(services) >= 2:
            # First service should be closest
            assert services[0]['distance_km'] <= services[1]['distance_km']

    def test_geospatial_search_sorts_by_price_asc(self):
        """Test price ascending sort."""
        response = self.client.get(
            '/api/v1/services/',
            {'lat': 40.7128, 'lng': -74.0060, 'radius_km': 10, 'sort_by': 'price_asc'}
        )

        assert response.status_code == 200
        data = response.json()
        services = data['data']['services']

        if len(services) >= 2:
            assert Decimal(services[0]['rate']) <= Decimal(services[1]['rate'])

    def test_geospatial_search_paginates(self):
        """Test pagination."""
        response = self.client.get(
            '/api/v1/services/',
            {'lat': 40.7128, 'lng': -74.0060, 'radius_km': 10, 'page': 1, 'limit': 1}
        )

        assert response.status_code == 200
        data = response.json()
        pagination = data['data']['pagination']

        assert pagination['page'] == 1
        assert pagination['limit'] == 1
        assert pagination['total'] >= 2  # At least 2 nearby services
        assert pagination['total_pages'] >= 2

    def test_search_response_structure(self):
        """Test that search response has correct structure."""
        response = self.client.get(
            '/api/v1/services/',
            {'lat': 40.7128, 'lng': -74.0060, 'radius_km': 10}
        )

        assert response.status_code == 200
        data = response.json()

        assert 'status' in data
        assert 'data' in data
        assert 'services' in data['data']
        assert 'pagination' in data['data']
        assert 'search_meta' in data['data']

        # Check search_meta
        search_meta = data['data']['search_meta']
        assert search_meta['center']['lat'] == 40.7128
        assert search_meta['center']['lng'] == -74.006
        assert search_meta['radius_km'] == 10

    def test_search_requires_lat_lng(self):
        """Test that lat and lng are required."""
        response = self.client.get('/api/v1/services/')
        assert response.status_code == 400

    def test_search_caches_results(self):
        """Test that search results are cached."""
        params = {'lat': 40.7128, 'lng': -74.0060, 'radius_km': 10}

        # First request
        response1 = self.client.get('/api/v1/services/', params)
        assert response1.status_code == 200

        # Second request should hit cache
        response2 = self.client.get('/api/v1/services/', params)
        assert response2.status_code == 200
        assert response1.json() == response2.json()


class ServiceManagementTests(TestCase):
    """Test cases for service CRUD operations."""

    def setUp(self):
        """Set up test data."""
        self.client = APIClient()

        self.taxonomy = Taxonomy.objects.create(
            classification=TaxonomyClassification.PRIMARY,
            industry_type='Construction',
            profession_skill='Plumber',
        )

        # Approved provider
        self.provider = User.objects.create_user(
            email='provider-crud@test.com',
            password='SecurePass123!',
            first_name='Provider',
            last_name='CRUD',
            role=UserRole.PROVIDER,
            classification=Classification.SECONDARY,
            vetting_status=VettingStatus.APPROVED,
        )
        self.provider_token = get_custom_token(self.provider)

        # Approved individual
        self.individual = User.objects.create_user(
            email='individual-crud@test.com',
            password='SecurePass123!',
            first_name='Individual',
            last_name='CRUD',
            role=UserRole.INDIVIDUAL,
            classification=Classification.PRIMARY,
            vetting_status=VettingStatus.APPROVED,
            provider_id=self.provider,
        )
        self.individual_token = get_custom_token(self.individual)

        # Customer (should not be able to create)
        self.customer = User.objects.create_user(
            email='customer-crud@test.com',
            password='SecurePass123!',
            first_name='Customer',
            last_name='CRUD',
            role=UserRole.CUSTOMER,
        )
        self.customer.profile_complete = True
        self.customer.save()
        self.customer_token = get_custom_token(self.customer)

        # Existing service
        self.service = Service.objects.create(
            owner=self.provider,
            taxonomy=self.taxonomy,
            title='Existing Service',
            description='Test',
            price_type=PriceType.HOURLY,
            rate=Decimal('50.00'),
            is_active=True,
        )

    def test_service_creation_by_provider(self):
        """Test that approved provider can create service."""
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.provider_token['access']}")

        response = self.client.post(
            '/api/v1/services/',
            {
                'taxonomy_id': str(self.taxonomy.id),
                'title': 'New Plumbing Service',
                'description': 'Professional plumbing',
                'price_type': 'DAILY',
                'rate': '300.00',
            },
            format='json'
        )

        assert response.status_code == 201
        data = response.json()
        assert 'service_id' in data
        assert data['display_format'] == '$300.00 / Day'
        assert data['status'] == 'active'

    def test_service_creation_by_individual(self):
        """Test that approved individual can create service."""
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.individual_token['access']}")

        response = self.client.post(
            '/api/v1/services/',
            {
                'taxonomy_id': str(self.taxonomy.id),
                'title': 'Individual Service',
                'description': 'Individual work',
                'price_type': 'HOURLY',
                'rate': '45.00',
            },
            format='json'
        )

        assert response.status_code == 201

    def test_service_creation_blocked_for_customer(self):
        """Test that customers cannot create services."""
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.customer_token['access']}")

        response = self.client.post(
            '/api/v1/services/',
            {
                'taxonomy_id': str(self.taxonomy.id),
                'title': 'Customer Service',
                'price_type': 'HOURLY',
                'rate': '50.00',
            },
            format='json'
        )

        assert response.status_code == 403
        data = response.json()
        assert 'code' in data
        assert data['code'] == 'role_forbidden'

    def test_service_creation_blocked_for_unapproved(self):
        """Test that unapproved providers cannot create services."""
        unapproved = User.objects.create_user(
            email='unapproved-crud@test.com',
            password='SecurePass123!',
            first_name='Unapproved',
            last_name='Provider',
            role=UserRole.PROVIDER,
            classification=Classification.SECONDARY,
            vetting_status=VettingStatus.PENDING,
        )
        token = get_custom_token(unapproved)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token['access']}")

        response = self.client.post(
            '/api/v1/services/',
            {
                'taxonomy_id': str(self.taxonomy.id),
                'title': 'Unapproved Service',
                'price_type': 'HOURLY',
                'rate': '50.00',
            },
            format='json'
        )

        assert response.status_code == 403
        data = response.json()
        assert data['code'] == 'vetting_required'

    def test_service_update_by_owner_only(self):
        """Test that only the owner can update a service."""
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.provider_token['access']}")

        response = self.client.put(
            f'/api/v1/services/{self.service.id}/',
            {
                'price_type': 'WEEKLY',
                'rate': '1000.00',
            },
            format='json'
        )

        assert response.status_code == 200
        data = response.json()
        assert data['display_format'] == '$1000.00 / Week'

        # Another user should not be able to update
        other_provider = User.objects.create_user(
            email='other-crud@test.com',
            password='SecurePass123!',
            first_name='Other',
            last_name='Provider',
            role=UserRole.PROVIDER,
            classification=Classification.SECONDARY,
            vetting_status=VettingStatus.APPROVED,
        )
        other_token = get_custom_token(other_provider)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {other_token['access']}")

        response = self.client.put(
            f'/api/v1/services/{self.service.id}/',
            {'rate': '1.00'},
            format='json'
        )
        assert response.status_code == 403

    def test_service_cannot_change_taxonomy(self):
        """Test that taxonomy cannot be changed on update."""
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.provider_token['access']}")

        other_taxonomy = Taxonomy.objects.create(
            classification=TaxonomyClassification.TERTIARY,
            industry_type='Healthcare',
            profession_skill='Nurse',
        )

        response = self.client.put(
            f'/api/v1/services/{self.service.id}/',
            {
                'taxonomy_id': str(other_taxonomy.id),
                'rate': '75.00',
            },
            format='json'
        )

        # Should succeed but not change taxonomy
        assert response.status_code == 200
        self.service.refresh_from_db()
        assert self.service.taxonomy == self.taxonomy  # Unchanged
        assert self.service.rate == Decimal('75.00')  # Changed

    def test_service_soft_delete(self):
        """Test soft delete sets is_active=False."""
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.provider_token['access']}")

        response = self.client.delete(f'/api/v1/services/{self.service.id}/')
        assert response.status_code == 200

        self.service.refresh_from_db()
        assert self.service.is_active is False

    def test_my_services_endpoint(self):
        """Test my-services endpoint returns user's services."""
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.provider_token['access']}")

        response = self.client.get('/api/v1/services/my-services/')
        assert response.status_code == 200
        data = response.json()
        assert 'services' in data
        assert 'pagination' in data


class ReviewSystemTests(TestCase):
    """Test cases for the rating and review system."""

    def setUp(self):
        """Set up test data for review tests."""
        self.client = APIClient()

        self.taxonomy = Taxonomy.objects.create(
            classification=TaxonomyClassification.PRIMARY,
            industry_type='Construction',
            profession_skill='Painter',
        )

        self.worker = User.objects.create_user(
            email='worker-reviews@test.com',
            password='SecurePass123!',
            first_name='Worker',
            last_name='Reviews',
            role=UserRole.PROVIDER,
            classification=Classification.SECONDARY,
            vetting_status=VettingStatus.APPROVED,
        )

        self.customer = User.objects.create_user(
            email='customer-reviews@test.com',
            password='SecurePass123!',
            first_name='Customer',
            last_name='Reviews',
            role=UserRole.CUSTOMER,
            vetting_status=VettingStatus.INCOMPLETE,
        )
        self.customer.profile_complete = True
        self.customer.save()

        self.service = Service.objects.create(
            owner=self.worker,
            taxonomy=self.taxonomy,
            title='Painting Service',
            description='Professional painting',
            price_type=PriceType.HOURLY,
            rate=Decimal('60.00'),
            is_active=True,
        )

        # Create a finalized booking
        from apps.bookings.models import Booking, BookingStatus
        self.booking = Booking.objects.create(
            customer=self.customer,
            worker=self.worker,
            service=self.service,
            status=BookingStatus.FINALIZED,
            duration=4,
            duration_type=PriceType.HOURLY,
            location_coords=Point(-74.0, 40.7, srid=4326),
            total_amount=Decimal('240.00'),
            scheduled_time='2024-01-01T10:00:00Z',
        )

        self.customer_token = get_custom_token(self.customer)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.customer_token['access']}")

    def test_review_creation_linked_to_booking(self):
        """Test creating a review linked to a booking."""
        response = self.client.post(
            '/api/v1/services/reviews/',
            {
                'booking': str(self.booking.id),
                'rating': 5,
                'comment': 'Excellent work!',
            },
            format='json'
        )

        assert response.status_code == 201
        data = response.json()
        assert data['rating'] == 5
        assert data['comment'] == 'Excellent work!'

        # Verify review exists
        review = Review.objects.filter(booking=self.booking).first()
        assert review is not None
        assert review.reviewer == self.customer
        assert review.reviewee == self.worker

    def test_average_rating_calculation(self):
        """Test that average rating is calculated correctly."""
        # Create multiple reviews
        from apps.bookings.models import Booking, BookingStatus

        customer2 = User.objects.create_user(
            email='customer2-reviews@test.com',
            password='SecurePass123!',
            first_name='Customer2',
            last_name='Reviews',
            role=UserRole.CUSTOMER,
        )
        customer2.profile_complete = True
        customer2.save()

        booking2 = Booking.objects.create(
            customer=customer2,
            worker=self.worker,
            service=self.service,
            status=BookingStatus.FINALIZED,
            duration=2,
            duration_type=PriceType.HOURLY,
            location_coords=Point(-74.0, 40.7, srid=4326),
            total_amount=Decimal('120.00'),
            scheduled_time='2024-01-02T10:00:00Z',
        )

        Review.objects.create(
            booking=self.booking,
            reviewer=self.customer,
            reviewee=self.worker,
            rating=5,
            comment='Great!',
        )
        Review.objects.create(
            booking=booking2,
            reviewer=customer2,
            reviewee=self.worker,
            rating=3,
            comment='Okay.',
        )

        stats = Review.get_average_rating(self.worker)
        assert stats['average_rating'] == 4.0
        assert stats['total_reviews'] == 2
        assert stats['rating_breakdown'][5] == 1
        assert stats['rating_breakdown'][3] == 1

    def test_duplicate_review_blocked(self):
        """Test that duplicate reviews for same booking are blocked."""
        Review.objects.create(
            booking=self.booking,
            reviewer=self.customer,
            reviewee=self.worker,
            rating=4,
            comment='First review',
        )

        response = self.client.post(
            '/api/v1/services/reviews/',
            {
                'booking': str(self.booking.id),
                'rating': 5,
                'comment': 'Duplicate review',
            },
            format='json'
        )

        assert response.status_code == 400

    def test_worker_reviews_endpoint(self):
        """Test getting reviews for a worker."""
        Review.objects.create(
            booking=self.booking,
            reviewer=self.customer,
            reviewee=self.worker,
            rating=5,
            comment='Excellent!',
        )

        response = self.client.get(f'/api/v1/users/{self.worker.id}/reviews/')
        assert response.status_code == 200
        data = response.json()
        assert 'reviews' in data
        assert data['average_rating'] == 5.0
        assert data['total_reviews'] == 1
        assert 'rating_breakdown' in data


class AIProfileTests(TestCase):
    """Test cases for AI profile generation."""

    def setUp(self):
        """Set up test data."""
        self.client = APIClient()

        self.user = User.objects.create_user(
            email='ai-user@test.com',
            password='SecurePass123!',
            first_name='AI',
            last_name='User',
            role=UserRole.PROVIDER,
            classification=Classification.SECONDARY,
            vetting_status=VettingStatus.APPROVED,
        )
        self.token = get_custom_token(self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token['access']}")

    def tearDown(self):
        """Clear cache after each test."""
        cache.clear()

    @patch('apps.users.ai_profiles.AIProfileGenerator._get_client')
    def test_ai_profile_generation_returns_valid_data(self, mock_get_client):
        """Test AI profile generation returns structured data."""
        mock_client = MagicMock()
        mock_get_client.return_value = mock_client

        mock_response = MagicMock()
        mock_response.choices = [MagicMock()]
        mock_response.choices[0].message.content = json.dumps({
            'bio': 'Experienced electrician with 10+ years in residential and commercial wiring.',
            'skills': ['Electrical Wiring', 'Circuit Design', 'Safety Compliance'],
            'certifications': ['Licensed Electrician', 'OSHA Safety'],
            'years_experience': '10+ years',
            'education': 'Associate Degree in Electrical Technology',
        })
        mock_client.ChatCompletion.create.return_value = mock_response

        from apps.users.ai_profiles import AIProfileService

        service = AIProfileService()
        result = service.generate_profile(
            user_id=str(self.user.id),
            industry_type='Construction',
            profession_skill='Electrician',
            classification='SECONDARY',
        )

        assert 'error' not in result
        assert 'bio' in result
        assert 'skills' in result
        assert 'certifications' in result
        assert 'years_experience' in result
        assert 'education' in result
        assert len(result['skills']) > 0

    @patch('apps.users.ai_profiles.AIProfileGenerator._get_client')
    def test_ai_profile_generation_fallback_on_error(self, mock_get_client):
        """Test fallback profile when AI generation fails."""
        mock_get_client.return_value = None  # Simulates missing client

        from apps.users.ai_profiles import AIProfileService

        service = AIProfileService()
        result = service.generate_profile(
            user_id=str(self.user.id),
            industry_type='Construction',
            profession_skill='Electrician',
            classification='SECONDARY',
        )

        assert 'error' not in result
        assert 'bio' in result
        assert 'skills' in result
        assert 'fallback' not in result  # Should return valid data, not error

    def test_ai_profile_endpoint(self):
        """Test the AI profile generation endpoint."""
        with patch('apps.users.views.AIProfileService') as mock_service:
            mock_instance = MagicMock()
            mock_instance.generate_profile.return_value = {
                'bio': 'Test bio',
                'skills': ['Skill 1', 'Skill 2'],
                'certifications': ['Cert 1'],
                'years_experience': '5+ years',
                'education': 'Bachelor\'s degree',
            }
            mock_service.return_value = mock_instance

            response = self.client.post(
                '/api/v1/users/generate-profile/',
                {
                    'industry_type': 'Construction',
                    'profession_skill': 'Carpenter',
                    'classification': 'SECONDARY',
                },
                format='json'
            )

            assert response.status_code == 200
            data = response.json()
            assert data['bio'] == 'Test bio'
            assert data['skills'] == ['Skill 1', 'Skill 2']

    def test_ai_rate_limiting(self):
        """Test AI endpoint rate limiting (5 per hour)."""
        with patch('apps.users.views.AIProfileService') as mock_service:
            mock_instance = MagicMock()
            mock_instance.generate_profile.return_value = {'bio': 'test'}
            mock_service.return_value = mock_instance

            # Make 5 requests
            for _ in range(5):
                response = self.client.post(
                    '/api/v1/users/generate-profile/',
                    {
                        'industry_type': 'Construction',
                        'profession_skill': 'Carpenter',
                        'classification': 'SECONDARY',
                    },
                    format='json'
                )
                assert response.status_code == 200

            # 6th request should be rate limited
            response = self.client.post(
                '/api/v1/users/generate-profile/',
                {
                    'industry_type': 'Construction',
                    'profession_skill': 'Carpenter',
                    'classification': 'SECONDARY',
                },
                format='json'
            )
            assert response.status_code == 429


class TaxonomyCacheTests(TestCase):
    """Test cases for taxonomy tree caching."""

    def setUp(self):
        """Set up test data."""
        self.client = APIClient()

        # Create taxonomy entries
        Taxonomy.objects.create(
            classification=TaxonomyClassification.PRIMARY,
            industry_type='Construction',
            profession_skill='Bricklayer',
        )
        Taxonomy.objects.create(
            classification=TaxonomyClassification.PRIMARY,
            industry_type='Construction',
            profession_skill='Carpenter',
        )
        Taxonomy.objects.create(
            classification=TaxonomyClassification.SECONDARY,
            industry_type='Healthcare',
            profession_skill='Nurse',
        )

    def tearDown(self):
        """Clear cache after each test."""
        cache.clear()

    def test_taxonomy_tree_cached_in_redis(self):
        """Test that taxonomy tree response is cached."""
        # First request - should not be cached
        response1 = self.client.get('/api/v1/taxonomy/')
        assert response1.status_code == 200
        data1 = response1.json()
        assert data1.get('cached') is False

        # Second request - should be cached
        response2 = self.client.get('/api/v1/taxonomy/')
        assert response2.status_code == 200
        data2 = response2.json()
        assert data2.get('cached') is True

    def test_taxonomy_tree_includes_service_counts(self):
        """Test that taxonomy tree includes active service counts."""
        # Create a provider and service
        provider = User.objects.create_user(
            email='tax-counts@test.com',
            password='SecurePass123!',
            first_name='Tax',
            last_name='Counts',
            role=UserRole.PROVIDER,
            classification=Classification.SECONDARY,
            vetting_status=VettingStatus.APPROVED,
        )
        taxonomy = Taxonomy.objects.filter(profession_skill='Bricklayer').first()
        Service.objects.create(
            owner=provider,
            taxonomy=taxonomy,
            title='Bricklaying',
            description='Brick work',
            price_type=PriceType.HOURLY,
            rate=Decimal('40.00'),
            is_active=True,
        )

        response = self.client.get('/api/v1/taxonomy/')
        assert response.status_code == 200
        data = response.json()

        # Find Bricklayer in the response and check count
        found_count = False
        for class_group in data.get('data', []):
            for industry in class_group.get('industries', []):
                for prof in industry.get('professions', []):
                    if prof.get('name') == 'Bricklayer':
                        assert prof.get('active_services_count') == 1
                        found_count = True
        assert found_count, "Bricklayer profession not found in taxonomy tree"


class LocationUpdateTests(TestCase):
    """Test cases for user location update API."""

    def setUp(self):
        """Set up test data."""
        self.client = APIClient()
        self.user = User.objects.create_user(
            email='location@test.com',
            password='SecurePass123!',
            first_name='Location',
            last_name='Test',
            role=UserRole.CUSTOMER,
        )
        self.user.profile_complete = True
        self.user.save()
        self.token = get_custom_token(self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {self.token['access']}")

    def test_location_update_success(self):
        """Test successful location update."""
        response = self.client.put(
            '/api/v1/users/location/',
            {'lat': 40.7128, 'lng': -74.0060},
            format='json'
        )

        assert response.status_code == 200
        data = response.json()
        assert data['success'] is True
        assert data['location']['lat'] == 40.7128
        assert data['location']['lng'] == -74.006

        # Verify in DB
        self.user.refresh_from_db()
        assert self.user.location is not None

    def test_location_update_invalid_coordinates(self):
        """Test location update with invalid coordinates."""
        response = self.client.put(
            '/api/v1/users/location/',
            {'lat': 999, 'lng': -74.0060},
            format='json'
        )
        assert response.status_code == 400

    def test_location_update_missing_params(self):
        """Test location update with missing parameters."""
        response = self.client.put(
            '/api/v1/users/location/',
            {'lat': 40.7128},
            format='json'
        )
        assert response.status_code == 400
