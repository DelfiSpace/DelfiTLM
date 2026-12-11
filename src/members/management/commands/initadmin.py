"""Custom command for initializing an admin user"""
import os

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand
from members.models import Member


class Command(BaseCommand):
    """Create an admin user when the database has no users yet.

    The account is read from the environment variables DJANGO_SUPERUSER_USERNAME,
    DJANGO_SUPERUSER_EMAIL and DJANGO_SUPERUSER_PASSWORD (the same names Django's
    createsuperuser uses). Without a password no account is created, and the
    password must pass the AUTH_PASSWORD_VALIDATORS rules.
    """

    help = "Create an admin user from the DJANGO_SUPERUSER_* environment variables"

    def handle(self, *args, **options):
        """Create and store admin user"""
        if Member.objects.exists():
            self.stdout.write('Admin account already exists')
            return

        username = os.environ.get('DJANGO_SUPERUSER_USERNAME', 'admin')
        email = os.environ.get('DJANGO_SUPERUSER_EMAIL', '')
        password = os.environ.get('DJANGO_SUPERUSER_PASSWORD')
        if not password:
            self.stdout.write('DJANGO_SUPERUSER_PASSWORD is not set, so no admin account was '
                              'created. Run "python manage.py createsuperuser" instead.')
            return

        try:
            validate_password(password, Member(username=username, email=email))
        except ValidationError as error:
            self.stderr.write('Admin account not created, the password does not pass the '
                              'password rules: ' + ' '.join(error.messages))
            return

        self.stdout.write(f'Creating account for {username}, {email}')
        admin = Member.objects.create_superuser(email=email,
                                                username=username,
                                                password=password
                                                )
        admin.is_active = True
        admin.is_admin = True
        admin.verified = True
        admin.save()
