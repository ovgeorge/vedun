from __future__ import annotations

import secrets
import string
import uuid
from datetime import timedelta

from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth.models import PermissionsMixin
from django.db import models
from django.utils import timezone


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email: str, display_name: str, password: str | None, **extra_fields):
        if not email:
            raise ValueError("Email is required.")
        if not display_name:
            raise ValueError("Display name is required.")

        email = self.normalize_email(email).lower()
        user = self.model(email=email, display_name=display_name, **extra_fields)
        if password:
            user.set_password(password)
        else:
            user.set_unusable_password()
        user.save(using=self._db)
        return user

    def create_user(self, email: str, display_name: str, password: str | None = None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        extra_fields.setdefault("is_active", True)
        return self._create_user(email, display_name, password, **extra_fields)

    def create_superuser(self, email: str, display_name: str, password: str | None = None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        extra_fields.setdefault("is_active", True)

        if extra_fields.get("is_staff") is not True:
            raise ValueError("Superuser must have is_staff=True.")
        if extra_fields.get("is_superuser") is not True:
            raise ValueError("Superuser must have is_superuser=True.")
        return self._create_user(email, display_name, password, **extra_fields)


class User(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    email = models.EmailField(unique=True)
    display_name = models.CharField(max_length=150)
    bio = models.TextField(blank=True)

    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    date_joined = models.DateTimeField(default=timezone.now)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["display_name"]

    class Meta:
        indexes = [
            models.Index(fields=["email"]),
            models.Index(fields=["display_name"]),
        ]

    def __str__(self) -> str:
        return self.display_name or self.email


class EmailOTP(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="email_otps")
    code_hash = models.CharField(max_length=128)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveIntegerField(default=0)

    class Meta:
        indexes = [
            models.Index(fields=["user", "created_at"]),
            models.Index(fields=["expires_at", "used_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.user_id} otp @ {self.created_at:%Y-%m-%d %H:%M}"

    def is_expired(self, *, now=None) -> bool:
        now = now or timezone.now()
        return now >= self.expires_at

    def is_used(self) -> bool:
        return self.used_at is not None

    def check_code(self, code: str) -> bool:
        return check_password(code, self.code_hash)

    @classmethod
    def create_for_user(cls, *, user: User, code: str, ttl_minutes: int = 30):
        now = timezone.now()
        return cls.objects.create(
            user=user,
            code_hash=make_password(code),
            expires_at=now + timedelta(minutes=ttl_minutes),
        )


def generate_numeric_code(length: int = 4) -> str:
    if length <= 0:
        raise ValueError("length must be > 0")
    digits = string.digits
    return "".join(secrets.choice(digits) for _ in range(length))
