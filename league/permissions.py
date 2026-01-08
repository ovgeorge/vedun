from rest_framework.permissions import BasePermission


MODERATOR_GROUP_NAME = "Moderators"


def is_moderator(user) -> bool:
    if not user.is_authenticated:
        return False
    if user.is_superuser or user.is_staff:
        return True
    return user.groups.filter(name=MODERATOR_GROUP_NAME).exists()


class IsModerator(BasePermission):
    def has_permission(self, request, view) -> bool:
        return is_moderator(request.user)
