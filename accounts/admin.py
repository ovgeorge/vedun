from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from accounts.models import EmailOTP, User


class UserCreationForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["email", "display_name", "bio", "is_active", "is_staff", "groups"]

    def save(self, commit=True):
        user: User = super().save(commit=False)
        user.set_unusable_password()
        if commit:
            user.save()
            self.save_m2m()
        return user


class UserChangeForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["email", "display_name", "bio", "is_active", "is_staff", "groups", "user_permissions"]


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    add_form = UserCreationForm
    form = UserChangeForm
    model = User

    list_display = ["email", "display_name", "is_active", "is_staff", "is_superuser"]
    list_filter = ["is_active", "is_staff", "is_superuser", "groups"]
    search_fields = ["email", "display_name"]
    ordering = ["email"]

    fieldsets = (
        (None, {"fields": ("email", "display_name", "bio")}),
        ("Права", {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")}),
        ("Даты", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "display_name", "bio", "is_active", "is_staff", "groups"),
            },
        ),
    )
    readonly_fields = ["last_login", "date_joined"]


@admin.register(EmailOTP)
class EmailOTPAdmin(admin.ModelAdmin):
    list_display = ["user", "created_at", "expires_at", "used_at", "attempts"]
    list_filter = ["used_at"]
    search_fields = ["user__email", "user__display_name"]
    ordering = ["-created_at"]
