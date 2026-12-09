from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated

from .models import User
from .permissions import HasRolePermission, Resource
from .serializers import UserListSerializer


class UserListView(ListAPIView):
    queryset = User.objects.filter(status=User.UserStatus.ACTIVE).order_by("name")
    serializer_class = UserListSerializer
    pagination_class = None
    permission_classes = [IsAuthenticated, HasRolePermission]
    permission_resource = Resource.USERS
