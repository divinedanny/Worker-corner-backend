"""
Management command to create an admin superuser.

Usage:
    python manage.py create_superuser --email admin@example.com --password SecurePass123
    python manage.py create_superuser --email admin@example.com --password SecurePass123 --first_name John --last_name Admin
"""

import getpass
import sys

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError

from apps.users.models import User


class Command(BaseCommand):
    help = 'Create admin superuser with full platform access'

    def add_arguments(self, parser):
        parser.add_argument(
            '--email',
            required=False,
            help='Email address for the admin user',
        )
        parser.add_argument(
            '--password',
            required=False,
            help='Password for the admin user (use interactively for security)',
        )
        parser.add_argument(
            '--first_name',
            default='Admin',
            help='First name (default: Admin)',
        )
        parser.add_argument(
            '--last_name',
            default='User',
            help='Last name (default: User)',
        )
        parser.add_argument(
            '--noinput',
            action='store_true',
            help='Non-interactive mode (use --email and --password)',
        )

    def handle(self, *args, **options):
        email = options.get('email')
        password = options.get('password')
        first_name = options['first_name']
        last_name = options['last_name']
        noinput = options['noinput']

        # Interactive mode
        if not noinput:
            if not email:
                email = input('Email address: ').strip()
            if not password:
                password = getpass.getpass('Password: ')
                confirm = getpass.getpass('Password (again): ')
                if password != confirm:
                    raise CommandError('Passwords do not match.')

        if not email:
            raise CommandError('Email address is required.')
        if not password:
            raise CommandError('Password is required.')

        # Validate password length
        if len(password) < 8:
            raise CommandError('Password must be at least 8 characters.')

        try:
            user = User.objects.create_superuser(
                email=email,
                password=password,
                first_name=first_name,
                last_name=last_name,
            )
            # Ensure role is set to ADMIN
            user.role = 'ADMIN'
            user.is_staff = True
            user.is_superuser = True
            user.save()

            self.stdout.write(
                self.style.SUCCESS(f'Admin user created successfully: {user.email}')
            )
            self.stdout.write(f'  Role: {user.role}')
            self.stdout.write(f'  Name: {user.full_name}')
            self.stdout.write(f'  ID: {user.id}')

        except IntegrityError:
            raise CommandError(f'A user with email "{email}" already exists.')
        except Exception as e:
            raise CommandError(f'Failed to create admin user: {e}')
