"""
Serializers for the Taxonomy app.

Handles serialization of taxonomy entries and tree structure building.
"""

from rest_framework import serializers

from .models import Classification, Taxonomy


class TaxonomySerializer(serializers.ModelSerializer):
    """Serializer for a single taxonomy entry."""

    class Meta:
        model = Taxonomy
        fields = [
            'id', 'classification', 'industry_type',
            'profession_skill', 'display_name',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']


class TaxonomyTreeSerializer(serializers.Serializer):
    """
    Serializer for the taxonomy tree response.

    Returns nested structure: classification -> industry -> [professions]
    """
    classification = serializers.CharField()
    classification_display = serializers.SerializerMethodField()
    industries = serializers.SerializerMethodField()

    def get_classification_display(self, obj: dict) -> str:
        """Return human-readable classification label."""
        classification = obj.get('classification', '')
        return dict(Classification.choices).get(classification, classification)

    def get_industries(self, obj: dict) -> list:
        """Return nested industry -> professions structure."""
        return obj.get('industries', [])


class TaxonomyCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating taxonomy entries (admin only)."""

    class Meta:
        model = Taxonomy
        fields = ['classification', 'industry_type', 'profession_skill']

    def validate(self, data: dict) -> dict:
        """Validate that the taxonomy entry doesn't already exist."""
        classification = data.get('classification')
        industry_type = data.get('industry_type', '').strip()
        profession_skill = data.get('profession_skill', '').strip()

        # Normalize casing
        data['industry_type'] = industry_type.title()
        data['profession_skill'] = profession_skill.title()

        if Taxonomy.objects.filter(
            classification=classification,
            industry_type__iexact=industry_type,
            profession_skill__iexact=profession_skill,
        ).exists():
            raise serializers.ValidationError(
                {'profession_skill': 'This profession already exists for the given classification and industry.'}
            )

        return data
