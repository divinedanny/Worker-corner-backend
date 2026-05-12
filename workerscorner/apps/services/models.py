"""
Services model for WorkersCorner.

Represents service offerings by providers/individuals with pricing,
classification, geospatial data for search, and the Review model
for ratings and feedback.
"""

import uuid
from decimal import Decimal

from django.contrib.gis.db import models as gis_models
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _


class PriceType(models.TextChoices):
    """Pricing interval choices."""
    HOURLY = 'HOURLY', _('Hourly')
    DAILY = 'DAILY', _('Daily')
    WEEKLY = 'WEEKLY', _('Weekly')
    MONTHLY = 'MONTHLY', _('Monthly')


class Service(models.Model):
    """
    Service offering by a provider or individual.

    Linked to a taxonomy entry for classification and supports
    geospatial search for nearby services.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text=_('Unique identifier for the service.')
    )
    owner = models.ForeignKey(
        'users.User',
        on_delete=models.CASCADE,
        related_name='services',
        help_text=_('Provider or Individual offering this service.')
    )
    taxonomy = models.ForeignKey(
        'taxonomy.Taxonomy',
        on_delete=models.PROTECT,
        related_name='services',
        help_text=_('Taxonomy classification for this service.')
    )
    title = models.CharField(
        max_length=200,
        help_text=_('Service title.')
    )
    description = models.TextField(
        blank=True,
        help_text=_('Detailed service description.')
    )
    price_type = models.CharField(
        max_length=20,
        choices=PriceType.choices,
        default=PriceType.HOURLY,
        help_text=_('Pricing interval (Hourly/Daily/Weekly/Monthly).')
    )
    rate = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        validators=[MinValueValidator(Decimal('0.01'))],
        help_text=_('Price rate per interval.')
    )
    location = gis_models.PointField(
        blank=True,
        null=True,
        srid=4326,
        geography=True,
        help_text=_('Service location (longitude, latitude).')
    )
    service_area_radius_km = models.PositiveIntegerField(
        default=10,
        help_text=_('Service area radius in kilometers.')
    )
    is_active = models.BooleanField(
        default=True,
        db_index=True,
        help_text=_('Whether the service is currently available.')
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'services'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['owner', 'is_active']),
            models.Index(fields=['is_active', 'price_type']),
            models.Index(fields=['taxonomy', 'is_active']),
            models.Index(fields=['price_type']),
            models.Index(fields=['rate']),
        ]
        verbose_name = _('service')
        verbose_name_plural = _('services')

    def __str__(self) -> str:
        return f'{self.title} ({self.owner.email})'

    @property
    def owner_role(self) -> str:
        """Return the owner's role."""
        return self.owner.role

    @property
    def owner_vetting_status(self) -> str:
        """Return the owner's vetting status."""
        return self.owner.vetting_status

    @property
    def formatted_rate(self) -> str:
        """Return formatted rate string."""
        return f'${self.rate}/{self.price_type.lower()}'

    @property
    def display_format(self) -> str:
        """Return human-readable price display."""
        price_labels = {
            'HOURLY': 'Hour',
            'DAILY': 'Day',
            'WEEKLY': 'Week',
            'MONTHLY': 'Month',
        }
        label = price_labels.get(self.price_type, self.price_type)
        return f'${self.rate} / {label}'


class Review(models.Model):
    """
    Review and rating model for completed bookings.

    Each booking can have one review from the customer to the worker.
    Reviews are linked to both the booking and the users involved.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text=_('Unique identifier for the review.')
    )
    booking = models.OneToOneField(
        'bookings.Booking',
        on_delete=models.CASCADE,
        related_name='review',
        help_text=_('The booking this review is for.')
    )
    reviewer = models.ForeignKey(
        'users.User',
        on_delete=models.CASCADE,
        related_name='reviews_given',
        help_text=_('User who wrote the review (customer).')
    )
    reviewee = models.ForeignKey(
        'users.User',
        on_delete=models.CASCADE,
        related_name='reviews_received',
        help_text=_('User being reviewed (worker/provider).')
    )
    rating = models.IntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(5)],
        help_text=_('Rating from 1 to 5 stars.')
    )
    comment = models.TextField(
        blank=True,
        help_text=_('Optional review comment text.')
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'reviews'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['reviewee', 'created_at']),
            models.Index(fields=['reviewer', 'created_at']),
            models.Index(fields=['rating']),
        ]
        verbose_name = _('review')
        verbose_name_plural = _('reviews')

    def __str__(self) -> str:
        return f'Review {self.rating}* by {self.reviewer.email} for {self.reviewee.email}'

    @property
    def rating_label(self) -> str:
        """Return a human-readable rating label."""
        labels = {
            1: 'Poor',
            2: 'Fair',
            3: 'Good',
            4: 'Very Good',
            5: 'Excellent',
        }
        return labels.get(self.rating, 'Unknown')

    @classmethod
    def get_average_rating(cls, user) -> dict:
        """
        Calculate average rating for a user.

        Returns:
            dict with average_rating (float), total_reviews (int), rating_breakdown (dict)
        """
        from django.db.models import Avg, Count

        reviews = cls.objects.filter(reviewee=user)
        total = reviews.count()

        if total == 0:
            return {
                'average_rating': 0.0,
                'total_reviews': 0,
                'rating_breakdown': {1: 0, 2: 0, 3: 0, 4: 0, 5: 0},
            }

        avg = reviews.aggregate(avg=Avg('rating'))['avg'] or 0.0
        breakdown = reviews.values('rating').annotate(count=Count('id'))
        breakdown_dict = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
        for item in breakdown:
            breakdown_dict[item['rating']] = item['count']

        return {
            'average_rating': round(float(avg), 1),
            'total_reviews': total,
            'rating_breakdown': breakdown_dict,
        }
