"""
Serializers for the Services app.

Handles service CRUD, geospatial search results, and review serialization.
"""

from decimal import Decimal

from rest_framework import serializers

from apps.taxonomy.serializers import TaxonomySerializer
from apps.users.serializers import UserSerializer

from .models import PriceType, Review, Service


class OwnerSummarySerializer(serializers.ModelSerializer):
    """
    Lightweight serializer for service owner details in search results.
    Includes essential info without full profile bloat.
    """

    provider_id = serializers.SerializerMethodField()
    profile_image_url = serializers.SerializerMethodField()

    class Meta:
        model = UserSerializer.Meta.model
        fields = [
            'id', 'first_name', 'last_name',
            'classification', 'vetting_status',
            'provider_id', 'profile_image_url',
        ]
        read_only_fields = fields

    def get_provider_id(self, obj) -> str:
        """Return the linked provider ID if applicable."""
        if hasattr(obj, 'provider_id') and obj.provider_id:
            return str(obj.provider_id.id)
        return ''

    def get_profile_image_url(self, obj) -> str:
        """Return profile image URL if available."""
        if hasattr(obj, 'profile_image') and obj.profile_image:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.profile_image.url)
            return obj.profile_image.url
        return ''


class TaxonomySummarySerializer(serializers.ModelSerializer):
    """
    Lightweight taxonomy serializer for search results.
    """

    class Meta:
        from apps.taxonomy.models import Taxonomy
        model = Taxonomy
        fields = ['id', 'industry_type', 'profession_skill']
        read_only_fields = fields


class ServiceSerializer(serializers.ModelSerializer):
    """
    Full serializer for reading service data.
    Includes owner details, taxonomy details, and computed fields.
    """

    owner_details = UserSerializer(source='owner', read_only=True)
    taxonomy_details = TaxonomySerializer(source='taxonomy', read_only=True)

    class Meta:
        model = Service
        fields = [
            'id', 'owner', 'owner_details', 'taxonomy', 'taxonomy_details',
            'title', 'description', 'price_type', 'rate', 'formatted_rate', 'display_format',
            'location', 'service_area_radius_km', 'is_active',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at', 'formatted_rate', 'display_format']


class ServiceListSerializer(serializers.ModelSerializer):
    """
    Optimized serializer for geospatial search results.
    Includes distance annotation, owner summary, and taxonomy info.
    """

    owner = serializers.SerializerMethodField()
    taxonomy = serializers.SerializerMethodField()
    distance_km = serializers.SerializerMethodField()
    display_format = serializers.CharField(read_only=True)

    class Meta:
        model = Service
        fields = [
            'id',
            'owner',
            'taxonomy',
            'price_type',
            'rate',
            'display_format',
            'distance_km',
        ]

    def get_owner(self, obj) -> dict:
        """Return owner summary."""
        from apps.users.serializers import UserSerializer
        return {
            'id': str(obj.owner.id),
            'first_name': obj.owner.first_name,
            'last_name': obj.owner.last_name,
            'classification': obj.owner.classification,
            'vetting_status': obj.owner.vetting_status,
            'provider_id': str(obj.owner.provider_id.id) if obj.owner.provider_id else None,
            'profile_image_url': self._get_profile_image_url(obj.owner),
        }

    def get_taxonomy(self, obj) -> dict:
        """Return taxonomy summary."""
        return {
            'industry_type': obj.taxonomy.industry_type,
            'profession_skill': obj.taxonomy.profession_skill,
        }

    def get_distance_km(self, obj) -> float:
        """
        Return distance in kilometers from the annotated distance.
        Distance is annotated by the geospatial query in meters.
        """
        if hasattr(obj, 'distance') and obj.distance is not None:
            # obj.distance is a Distance object in meters
            return round(obj.distance.m / 1000, 1) if obj.distance.m else 0.0
        return 0.0

    def _get_profile_image_url(self, owner) -> str:
        """Get profile image URL for an owner."""
        if hasattr(owner, 'profile_image') and owner.profile_image:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(owner.profile_image.url)
            return owner.profile_image.url
        return ''


class ServiceCreateSerializer(serializers.ModelSerializer):
    """
    Serializer for creating/updating services.
    Handles taxonomy linking and price validation.
    """

    taxonomy_id = serializers.UUIDField(write_only=True, required=True)

    class Meta:
        model = Service
        fields = [
            'taxonomy_id', 'title', 'description',
            'price_type', 'rate', 'location',
            'service_area_radius_km', 'is_active',
        ]

    def validate(self, data):
        """Validate that the owner can create services and data is valid."""
        request = self.context.get('request')
        if request and hasattr(request, 'user'):
            user = request.user
            if not user.can_provide_services:
                raise serializers.ValidationError(
                    'You must be an approved provider or individual to create services.'
                )

        # Validate price_type
        price_type = data.get('price_type')
        if price_type:
            valid_types = [pt[0] for pt in PriceType.choices]
            if price_type not in valid_types:
                raise serializers.ValidationError(
                    {'price_type': f'Invalid price type. Must be one of: {valid_types}'}
                )

        # Validate rate
        rate = data.get('rate')
        if rate is not None and rate <= 0:
            raise serializers.ValidationError(
                {'rate': 'Rate must be greater than zero.'}
            )

        return data

    def validate_taxonomy_id(self, value):
        """Validate that the taxonomy exists."""
        from apps.taxonomy.models import Taxonomy
        try:
            Taxonomy.objects.get(id=value)
        except Taxonomy.DoesNotExist:
            raise serializers.ValidationError('Taxonomy not found.')
        return value

    def create(self, validated_data):
        """Create service with taxonomy linking."""
        from apps.taxonomy.models import Taxonomy

        taxonomy_id = validated_data.pop('taxonomy_id')
        taxonomy = Taxonomy.objects.get(id=taxonomy_id)

        # Set owner from request context
        request = self.context.get('request')
        owner = request.user if request else None

        service = Service.objects.create(
            owner=owner,
            taxonomy=taxonomy,
            **validated_data
        )
        return service

    def update(self, instance, validated_data):
        """Update service - taxonomy cannot be changed."""
        # Remove taxonomy_id if provided (cannot change taxonomy)
        validated_data.pop('taxonomy_id', None)

        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        return instance


class ServiceDetailSerializer(serializers.ModelSerializer):
    """
    Full service serializer with owner profile and reviews summary.
    Used for GET /api/v1/services/:id/
    """

    owner = serializers.SerializerMethodField()
    taxonomy = serializers.SerializerMethodField()
    distance_km = serializers.SerializerMethodField()
    display_format = serializers.CharField(read_only=True)
    reviews_summary = serializers.SerializerMethodField()

    class Meta:
        model = Service
        fields = [
            'id',
            'owner',
            'taxonomy',
            'title', 'description',
            'price_type', 'rate', 'display_format',
            'location', 'service_area_radius_km',
            'is_active',
            'distance_km',
            'reviews_summary',
            'created_at', 'updated_at',
        ]
        read_only_fields = fields

    def get_owner(self, obj) -> dict:
        """Return detailed owner profile."""
        from apps.users.serializers import UserSerializer
        owner_data = UserSerializer(obj.owner).data
        # Add review stats
        review_stats = Review.get_average_rating(obj.owner)
        owner_data['average_rating'] = review_stats['average_rating']
        owner_data['total_reviews'] = review_stats['total_reviews']
        return owner_data

    def get_taxonomy(self, obj) -> dict:
        """Return taxonomy details."""
        return {
            'id': str(obj.taxonomy.id),
            'classification': obj.taxonomy.classification,
            'industry_type': obj.taxonomy.industry_type,
            'profession_skill': obj.taxonomy.profession_skill,
        }

    def get_distance_km(self, obj) -> float:
        """Return distance in km if annotated."""
        if hasattr(obj, 'distance') and obj.distance is not None:
            return round(obj.distance.m / 1000, 1) if obj.distance.m else 0.0
        return 0.0

    def get_reviews_summary(self, obj) -> dict:
        """Return reviews summary for the service owner."""
        return Review.get_average_rating(obj.owner)


class ServiceSearchSerializer(serializers.Serializer):
    """
    Serializer for validating service search query parameters.
    """

    lat = serializers.FloatField(required=True, min_value=-90, max_value=90)
    lng = serializers.FloatField(required=True, min_value=-180, max_value=180)
    radius_km = serializers.IntegerField(required=False, min_value=1, max_value=100, default=10)
    classification = serializers.CharField(required=False, allow_blank=True)
    industry_type = serializers.CharField(required=False, allow_blank=True)
    profession_skill = serializers.CharField(required=False, allow_blank=True)
    price_type = serializers.ChoiceField(choices=PriceType.choices, required=False)
    min_rate = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, min_value=Decimal('0'))
    max_rate = serializers.DecimalField(max_digits=10, decimal_places=2, required=False, min_value=Decimal('0'))
    sort_by = serializers.CharField(required=False, default='distance')
    page = serializers.IntegerField(required=False, min_value=1, default=1)
    limit = serializers.IntegerField(required=False, min_value=1, max_value=100, default=20)

    def validate_sort_by(self, value):
        """Validate sort_by parameter."""
        valid_sorts = ['distance', 'rating', 'price_asc', 'price_desc']
        if value not in valid_sorts:
            raise serializers.ValidationError(
                f"Invalid sort_by. Must be one of: {', '.join(valid_sorts)}"
            )
        return value


class ReviewCreateSerializer(serializers.ModelSerializer):
    """
    Serializer for creating reviews.
    Validates that the reviewer is the customer of the booking.
    """

    class Meta:
        model = Review
        fields = ['booking', 'rating', 'comment']

    def validate(self, data):
        """Validate review creation."""
        request = self.context.get('request')
        if not request:
            raise serializers.ValidationError('Request context required.')

        user = request.user
        booking = data['booking']

        # Only the customer can review
        if booking.customer != user:
            raise serializers.ValidationError(
                'Only the customer can review a booking.'
            )

        # Booking must be finalized
        if booking.status != 'FINALIZED':
            raise serializers.ValidationError(
                'Can only review finalized bookings.'
            )

        # Check if review already exists
        if hasattr(booking, 'review') and booking.review:
            raise serializers.ValidationError(
                'A review already exists for this booking.'
            )

        return data

    def validate_rating(self, value):
        """Validate rating is 1-5."""
        if value < 1 or value > 5:
            raise serializers.ValidationError('Rating must be between 1 and 5.')
        return value

    def create(self, validated_data):
        """Create review with reviewer and reviewee set from booking."""
        booking = validated_data['booking']
        review = Review.objects.create(
            booking=booking,
            reviewer=booking.customer,
            reviewee=booking.worker,
            **validated_data
        )
        return review


class ReviewListSerializer(serializers.ModelSerializer):
    """
    Serializer for listing reviews.
    Includes reviewer info for display.
    """

    reviewer_name = serializers.CharField(source='reviewer.full_name', read_only=True)
    booking_id = serializers.UUIDField(source='booking.id', read_only=True)

    class Meta:
        model = Review
        fields = [
            'id', 'booking_id',
            'reviewer_name', 'rating', 'comment',
            'rating_label',
            'created_at',
        ]
        read_only_fields = fields


class ServiceCreateResponseSerializer(serializers.Serializer):
    """
    Response serializer for service creation.
    Matches the expected output format.
    """

    service_id = serializers.UUIDField(source='id')
    display_format = serializers.CharField()
    status = serializers.SerializerMethodField()

    def get_status(self, obj) -> str:
        return 'active' if obj.is_active else 'inactive'
