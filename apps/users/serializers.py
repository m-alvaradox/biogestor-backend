from rest_framework import serializers

from .models import User


class UserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ["id", "name"]


class UserListSerializer(serializers.ModelSerializer):
    role = serializers.CharField(source="role_id", read_only=True)

    class Meta:
        model = User
        fields = ["id", "name", "email", "role", "dept", "status"]


class CurrentUserSerializer(serializers.ModelSerializer):
    role = serializers.CharField(source="role_id", read_only=True)

    class Meta:
        model = User
        fields = ["id", "name", "email", "role", "dept"]


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(trim_whitespace=False)
