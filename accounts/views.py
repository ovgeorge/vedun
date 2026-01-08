from __future__ import annotations

from django.contrib import messages
from django.contrib.auth import login as auth_login, logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from accounts.forms import EmailOTPLoginForm, ProfileForm
from accounts.models import User
from accounts.services import issue_email_otp, verify_email_otp


@require_http_methods(["GET", "POST"])
def login(request: HttpRequest) -> HttpResponse:
    if request.user.is_authenticated:
        return redirect("markets")

    form = EmailOTPLoginForm(request.POST or None)

    if request.method == "POST":
        action = request.POST.get("action") or ""
        action = action.lower().strip()
        if action not in {"send", "verify"}:
            action = "verify" if (request.POST.get("code") or "").strip() else "send"

        if form.is_valid():
            email = form.cleaned_data["email"].lower()
            code = form.cleaned_data["code"]

            user = User.objects.filter(email__iexact=email, is_active=True).first()

            if action == "send":
                if user:
                    issue_email_otp(
                        user=user,
                        code_length=settings.VEDUN_OTP_CODE_LENGTH,
                        ttl_minutes=settings.VEDUN_OTP_TTL_MINUTES,
                    )
                messages.success(
                    request,
                    "Если этот email добавлен администратором, мы отправили код для входа.",
                )
            else:
                if not code:
                    messages.error(request, "Введите 4‑значный код из письма.")
                elif not user or not verify_email_otp(user=user, code=code):
                    messages.error(request, "Неверный код или email.")
                else:
                    auth_login(request, user, backend="django.contrib.auth.backends.ModelBackend")
                    return redirect("markets")
        else:
            messages.error(request, "Проверьте email и код.")

    return render(request, "accounts/login.html", {"form": form})


@login_required
@require_http_methods(["GET", "POST"])
def profile(request: HttpRequest) -> HttpResponse:
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Профиль обновлён.")
        return redirect("profile")
    return render(request, "accounts/profile.html", {"form": form})


@require_http_methods(["GET", "POST"])
def logout(request: HttpRequest) -> HttpResponse:
    auth_logout(request)
    return redirect("login")
