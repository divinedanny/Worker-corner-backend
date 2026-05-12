"""
AI Profile Generation for WorkersCorner.

Uses OpenAI to generate professional profiles for Secondary/Tertiary
classifications, suggest professions for industries, and provide
intelligent profile enhancement.
"""

import json
import logging
import time
from typing import Dict, List, Optional

from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

# Rate limiting: max requests per hour per user
AI_RATE_LIMIT_HOURLY = 5
AI_RATE_LIMIT_KEY_PREFIX = 'ai_rate_limit:'
AI_RATE_LIMIT_WINDOW_SECONDS = 3600  # 1 hour


def check_rate_limit(user_id: str) -> bool:
    """
    Check if user has exceeded AI request rate limit.

    Args:
        user_id: User ID string.

    Returns:
        True if request is allowed, False if rate limited.
    """
    cache_key = f'{AI_RATE_LIMIT_KEY_PREFIX}{user_id}'
    current_count = cache.get(cache_key, 0)

    if current_count >= AI_RATE_LIMIT_HOURLY:
        return False

    # Increment counter
    if current_count == 0:
        cache.set(cache_key, 1, timeout=AI_RATE_LIMIT_WINDOW_SECONDS)
    else:
        cache.incr(cache_key)

    return True


def get_rate_limit_reset_time(user_id: str) -> int:
    """
    Get remaining seconds until rate limit resets.

    Args:
        user_id: User ID string.

    Returns:
        Seconds until reset, or 0 if not rate limited.
    """
    cache_key = f'{AI_RATE_LIMIT_KEY_PREFIX}{user_id}'
    ttl = cache.ttl(cache_key)
    return ttl if ttl else 0


class AIProfileGenerator:
    """
    Generate professional profiles for Secondary/Tertiary classifications
    using OpenAI's GPT models.
    """

    def __init__(self):
        self.api_key = getattr(settings, 'OPENAI_API_KEY', '')
        if not self.api_key:
            logger.warning('OPENAI_API_KEY not configured. AI features will use fallback.')

    def _get_client(self):
        """Get OpenAI client with proper configuration."""
        try:
            import openai
            openai.api_key = self.api_key
            return openai
        except ImportError:
            logger.error('openai package not installed.')
            return None

    def generate_professional_profile(
        self,
        industry_type: str,
        profession_skill: str,
        classification: str,
    ) -> Dict:
        """
        Generate a comprehensive professional profile using OpenAI.

        Args:
            industry_type: The industry (e.g., 'Construction').
            profession_skill: The profession/skill (e.g., 'Electrician').
            classification: PRIMARY, SECONDARY, or TERTIARY.

        Returns:
            Dict with bio, skills, certifications, years_experience, education.
        """
        level_description = 'Senior/Executive' if classification == 'TERTIARY' else 'Mid-level Professional'

        prompt = f"""Create a professional profile for a {profession_skill} in the {industry_type} industry.
Classification level: {classification} ({level_description}).

Generate:
1. A compelling professional bio (150-200 words)
2. Key skills array (8-12 relevant skills)
3. Typical certifications for this role
4. Years of experience expected
5. Education background

Return ONLY valid JSON with this exact structure:
{{
    "bio": "...",
    "skills": ["..."],
    "certifications": ["..."],
    "years_experience": "...",
    "education": "..."
}}"""

        client = self._get_client()
        if not client:
            return self.get_fallback_profile(profession_skill, industry_type, classification)

        try:
            response = client.ChatCompletion.create(
                model="gpt-4",
                messages=[
                    {
                        "role": "system",
                        "content": "You are a professional profile generator. Return only valid JSON."
                    },
                    {"role": "user", "content": prompt}
                ],
                temperature=0.7,
                max_tokens=800,
            )

            content = response.choices[0].message.content.strip()

            # Handle potential markdown code block
            if content.startswith('```json'):
                content = content[7:]
            if content.startswith('```'):
                content = content[3:]
            if content.endswith('```'):
                content = content[:-3]

            content = content.strip()
            result = json.loads(content)

            # Validate required fields
            required_fields = ['bio', 'skills', 'certifications', 'years_experience', 'education']
            for field in required_fields:
                if field not in result:
                    result[field] = ''

            return result

        except Exception as e:
            logger.error(f'AI profile generation failed: {e}')
            return self.get_fallback_profile(profession_skill, industry_type, classification)

    def suggest_professions_for_industry(
        self,
        industry_type: str,
        classification: str,
    ) -> List[str]:
        """
        Suggest professions for a given industry using AI.

        Args:
            industry_type: The industry to suggest professions for.
            classification: PRIMARY, SECONDARY, or TERTIARY.

        Returns:
            List of profession name strings.
        """
        prompt = f"""List 10 {classification} level professions/skills for the {industry_type} industry.
Return ONLY a valid JSON array of profession names, like: ["profession1", "profession2", ...]
No additional text or explanation."""

        client = self._get_client()
        if not client:
            return []

        try:
            response = client.ChatCompletion.create(
                model="gpt-3.5-turbo",
                messages=[
                    {
                        "role": "system",
                        "content": "Return only valid JSON array of profession names. No other text."
                    },
                    {"role": "user", "content": prompt}
                ],
                temperature=0.7,
                max_tokens=300,
            )

            content = response.choices[0].message.content.strip()

            # Handle potential markdown code block
            if content.startswith('```json'):
                content = content[7:]
            if content.startswith('```'):
                content = content[3:]
            if content.endswith('```'):
                content = content[:-3]

            content = content.strip()
            return json.loads(content)

        except Exception as e:
            logger.error(f'AI profession suggestion failed: {e}')
            return []

    def get_fallback_profile(
        self,
        profession_skill: str,
        industry_type: str,
        classification: str,
    ) -> Dict:
        """
        Return a template profile if AI generation fails.

        Args:
            profession_skill: The profession/skill.
            industry_type: The industry.
            classification: Classification tier.

        Returns:
            Dict with fallback profile data.
        """
        years = "5+ years" if classification == 'TERTIARY' else "2+ years"

        return {
            "bio": (
                f"Experienced {profession_skill} specializing in {industry_type} "
                f"with {years} of hands-on expertise. Committed to delivering "
                f"high-quality work, maintaining safety standards, and exceeding "
                f"client expectations. Skilled in industry best practices, "
                f"troubleshooting, and collaborating with diverse teams to achieve "
                f"project goals on time and within budget."
            ),
            "skills": [
                f"{profession_skill} Expertise",
                "Industry Knowledge",
                "Quality Assurance",
                "Safety Compliance",
                "Problem Solving",
                "Technical Documentation",
                "Project Management",
                "Client Communication",
            ],
            "certifications": [
                f"Professional {profession_skill} Certification",
                "Industry Safety Certificate",
            ],
            "years_experience": years,
            "education": "Bachelor's degree in relevant field or equivalent vocational training",
        }


class AIProfileService:
    """
    Service layer for AI profile operations.
    Handles caching, rate limiting, and business logic.
    """

    def __init__(self):
        self.generator = AIProfileGenerator()

    def generate_profile(
        self,
        user_id: str,
        industry_type: str,
        profession_skill: str,
        classification: str,
    ) -> Dict:
        """
        Generate a professional profile with rate limiting.

        Args:
            user_id: The requesting user's ID (for rate limiting).
            industry_type: The industry.
            profession_skill: The profession/skill.
            classification: PRIMARY, SECONDARY, or TERTIARY.

        Returns:
            Dict with profile data or error info.
        """
        # Check rate limit
        if not check_rate_limit(user_id):
            reset_time = get_rate_limit_reset_time(user_id)
            return {
                'error': 'Rate limit exceeded. Maximum 5 AI requests per hour.',
                'code': 'rate_limited',
                'retry_after_seconds': reset_time,
            }

        # Validate classification
        if classification not in ('SECONDARY', 'TERTIARY'):
            return {
                'error': 'AI profile generation is only available for Secondary and Tertiary classifications.',
                'code': 'invalid_classification',
            }

        result = self.generator.generate_professional_profile(
            industry_type=industry_type,
            profession_skill=profession_skill,
            classification=classification,
        )

        return result

    def suggest_professions(
        self,
        user_id: str,
        industry_type: str,
        classification: str,
    ) -> Dict:
        """
        Suggest professions for an industry with rate limiting.

        Args:
            user_id: The requesting user's ID (for rate limiting).
            industry_type: The industry.
            classification: PRIMARY, SECONDARY, or TERTIARY.

        Returns:
            Dict with professions list or error info.
        """
        # Check rate limit (uses same limit pool)
        if not check_rate_limit(user_id):
            reset_time = get_rate_limit_reset_time(user_id)
            return {
                'error': 'Rate limit exceeded. Maximum 5 AI requests per hour.',
                'code': 'rate_limited',
                'retry_after_seconds': reset_time,
            }

        professions = self.generator.suggest_professions_for_industry(
            industry_type=industry_type,
            classification=classification,
        )

        return {
            'professions': professions,
            'industry_type': industry_type,
            'classification': classification,
        }
