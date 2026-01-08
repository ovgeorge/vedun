from __future__ import annotations

import re

from datetime import timedelta

from django.core import mail
from django.test import TestCase
from django.utils import timezone

from accounts.models import EmailOTP, User
from accounts.services import issue_email_otp, verify_email_otp


class EmailOTPTests(TestCase):
    def test_issue_and_verify(self):
        user = User.objects.create_user(email="u@example.com", display_name="U")
        issue_email_otp(user=user, code_length=4, ttl_minutes=30)

        self.assertEqual(len(mail.outbox), 1)
        match = re.search(r"(\d{4})", mail.outbox[0].subject)
        self.assertIsNotNone(match)
        code = match.group(1)

        self.assertTrue(verify_email_otp(user=user, code=code))
        self.assertFalse(verify_email_otp(user=user, code=code))

    def test_expired_code_fails(self):
        user = User.objects.create_user(email="u@example.com", display_name="U")
        issue_email_otp(user=user, code_length=4, ttl_minutes=30)
        otp = EmailOTP.objects.filter(user=user).latest("created_at")
        EmailOTP.objects.filter(pk=otp.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertFalse(verify_email_otp(user=user, code="0000"))
