"""The administrator changes roles and permissions here, without touching the code."""

from django.contrib import admin

from .models import AccessPermission, Role, User


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ["code", "name", "is_active"]
    filter_horizontal = ["permissions"]


@admin.register(AccessPermission)
class AccessPermissionAdmin(admin.ModelAdmin):
    list_display = ["resource", "action", "description"]
    list_filter = ["resource", "action"]


@admin.register(User)
class UserAdmin(admin.ModelAdmin):
    list_display = ["name", "email", "role", "status"]
    list_filter = ["role", "status"]
    search_fields = ["name", "email"]
    exclude = ["password"]
