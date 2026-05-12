"""
Taxonomy model for WorkersCorner.

Stores the 22-industry tree with classification tiers.
Each record represents a specific profession/skill within an industry.
"""

import uuid

from django.db import models
from django.utils.translation import gettext_lazy as _


class Classification(models.TextChoices):
    """Business classification tier choices."""
    TERTIARY = 'TERTIARY', _('Tertiary')
    SECONDARY = 'SECONDARY', _('Secondary')
    PRIMARY = 'PRIMARY', _('Primary')


class Taxonomy(models.Model):
    """
    Taxonomy entry representing an industry/profession combination.

    The 22 industries are stored as industry_type, with each profession_skill
    being a leaf node under a specific classification tier.
    """

    id = models.UUIDField(
        primary_key=True,
        default=uuid.uuid4,
        editable=False,
        help_text=_('Unique identifier for the taxonomy entry.')
    )
    classification = models.CharField(
        max_length=20,
        choices=Classification.choices,
        db_index=True,
        help_text=_('Business classification tier (Tertiary/Secondary/Primary).')
    )
    industry_type = models.CharField(
        max_length=100,
        db_index=True,
        help_text=_('Industry category (e.g., Construction, Healthcare).')
    )
    profession_skill = models.CharField(
        max_length=150,
        db_index=True,
        help_text=_('Specific profession or skill within the industry.')
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'taxonomy'
        ordering = ['classification', 'industry_type', 'profession_skill']
        indexes = [
            models.Index(fields=['classification', 'industry_type']),
            models.Index(fields=['classification', 'industry_type', 'profession_skill']),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=['classification', 'industry_type', 'profession_skill'],
                name='unique_taxonomy_entry'
            )
        ]
        verbose_name = _('taxonomy')
        verbose_name_plural = _('taxonomies')

    def __str__(self) -> str:
        return f'{self.classification} > {self.industry_type} > {self.profession_skill}'

    @property
    def display_name(self) -> str:
        """Human-readable display name."""
        return f'{self.industry_type} - {self.profession_skill}'
