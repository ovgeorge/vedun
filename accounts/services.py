from __future__ import annotations

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.utils import timezone

from accounts.models import EmailOTP, User, generate_numeric_code


class OTPError(Exception):
    pass


def issue_email_otp(*, user: User, code_length: int = 4, ttl_minutes: int = 30) -> None:
    now = timezone.now()
    code = generate_numeric_code(code_length)

    subject = f"Код входа Vedun: {code}"
    message = (
        "Ваш код для входа в Vedun:\n\n"
        f"{code}\n\n"
        f"Срок действия: {ttl_minutes} минут.\n"
    )

    from_email = getattr(settings, "DEFAULT_FROM_EMAIL", None) or None

    with transaction.atomic():
        EmailOTP.objects.filter(user=user, used_at__isnull=True).update(used_at=now)
        EmailOTP.create_for_user(user=user, code=code, ttl_minutes=ttl_minutes)
        send_mail(
            subject=subject,
            message=message,
            from_email=from_email,
            recipient_list=[user.email],
            fail_silently=False,
        )


def verify_email_otp(*, user: User, code: str) -> bool:
    now = timezone.now()
    otp = (
        EmailOTP.objects.filter(user=user, used_at__isnull=True, expires_at__gt=now)
        .order_by("-created_at")
        .first()
    )
    if not otp:
        return False

    ok = otp.check_code(code)
    if ok:
        otp.used_at = now
        otp.save(update_fields=["used_at"])
        return True

    otp.attempts += 1
    otp.save(update_fields=["attempts"])
    return False

