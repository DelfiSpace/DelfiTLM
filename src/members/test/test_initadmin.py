"""Tests for the initadmin management command"""
import os
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from members.models import Member

STRONG_PASSWORD = 'Delfi-PQ-2026!x'


class InitAdminTest(TestCase):
    """initadmin only creates an admin from the environment, with a password that passes the rules"""

    def run_initadmin(self, **env):
        """Run initadmin with only the given DJANGO_SUPERUSER_* variables set"""
        clean_env = {k: v for k, v in os.environ.items() if not k.startswith('DJANGO_SUPERUSER_')}
        clean_env.update(env)
        out, err = StringIO(), StringIO()
        with patch.dict(os.environ, clean_env, clear=True):
            call_command('initadmin', stdout=out, stderr=err)
        return out.getvalue(), err.getvalue()

    def test_no_password_creates_no_user(self):
        """Without DJANGO_SUPERUSER_PASSWORD no account is created"""
        out, _ = self.run_initadmin()
        self.assertFalse(Member.objects.exists())
        self.assertIn('createsuperuser', out)

    def test_weak_password_is_refused(self):
        """A password that fails the validators is refused"""
        _, err = self.run_initadmin(DJANGO_SUPERUSER_PASSWORD='1234')
        self.assertFalse(Member.objects.exists())
        self.assertIn('password rules', err)

    def test_strong_password_creates_superuser(self):
        """A strong password from the environment creates a verified superuser"""
        self.run_initadmin(DJANGO_SUPERUSER_USERNAME='opsadmin',
                           DJANGO_SUPERUSER_EMAIL='ops@example.com',
                           DJANGO_SUPERUSER_PASSWORD=STRONG_PASSWORD)
        admin = Member.objects.get(username='opsadmin')
        self.assertTrue(admin.is_superuser)
        self.assertTrue(admin.verified)
        self.assertTrue(admin.check_password(STRONG_PASSWORD))

    def test_existing_users_are_kept(self):
        """No admin is added when the database already has users"""
        Member.objects.create_user(username='someone', email='someone@example.com',
                                   password=STRONG_PASSWORD)
        out, _ = self.run_initadmin(DJANGO_SUPERUSER_PASSWORD=STRONG_PASSWORD)
        self.assertEqual(Member.objects.count(), 1)
        self.assertIn('already exists', out)
