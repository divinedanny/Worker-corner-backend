"""
Custom user manager for the WorkersCorner User model.
"""

from django.contrib.auth.models import BaseUserManager
from django.utils.translation import gettext_lazy as _


class UserManager(BaseUserManager):
    """Custom user manager with email-based authentication."""

    def create_user(self, email: str, password: str = None, **extra_fields):
        """Create and return a regular user with the given email and password."""
        if not email:
            raise ValueError(_('The Email field must be set.'))

        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)

        if password:
            user.set_password(password)
        else:
            raise ValueError(_('The Password field must be set.'))

        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str = None, **extra_fields):
        """Create and return a superuser with all permissions."""
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        extra_fields.setdefault('role', 'ADMIN')
        extra_fields.setdefault('vetting_status', 'APPROVED')
        extra_fields.setdefault('profile_complete', True)

        if extra_fields.get('is_staff') is not True:
            raise ValueError(_('Superuser must have is_staff=True.'))
        if extra_fields.get('is_superuser') is not True:
            raise ValueError(_('Superuser must have is_superuser=True.'))

        return self.create_user(email, password, **extra_fields)

    def get_by_natural_key(self, email):
        """Look up user by email (case-insensitive)."""
        return self.get(email__iexact=email)
