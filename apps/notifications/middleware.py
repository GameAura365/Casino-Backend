"""
JWT Authentication Middleware for Django Channels WebSockets.
Extracts JWT access token from Query String (?token=...) or Authorization header.
Populates scope['user'] with the authenticated User instance.
"""
from urllib.parse import parse_qs
from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.tokens import AccessToken

User = get_user_model()


@database_sync_to_async
def get_user_from_jwt_token(token_string: str):
    """
    Validates SimpleJWT access token and retrieves corresponding active user.
    """
    if not token_string:
        return AnonymousUser()

    try:
        access_token = AccessToken(token_string)
        user_id = access_token.get('user_id')
        if not user_id:
            return AnonymousUser()
        return User.objects.get(id=user_id, is_active=True)
    except (InvalidToken, TokenError, User.DoesNotExist, Exception):
        return AnonymousUser()


class JWTAuthMiddleware(BaseMiddleware):
    """
    Channels middleware that authenticates WebSocket connections via JWT.
    Supports:
    1. Query param: `ws://host/ws/notifications/?token=<jwt_access_token>`
    2. Header: `Authorization: Bearer <jwt_access_token>`
    """

    async def __call__(self, scope, receive, send):
        # 1. Attempt token extraction from query string
        token = None
        query_string = scope.get('query_string', b'').decode('utf-8')
        query_params = parse_qs(query_string)
        if 'token' in query_params:
            token = query_params['token'][0]

        # 2. Attempt token extraction from headers if not in query string
        if not token:
            headers = dict(scope.get('headers', []))
            auth_header = headers.get(b'authorization', b'').decode('utf-8')
            if auth_header.startswith('Bearer '):
                token = auth_header.split('Bearer ')[1].strip()

        # 3. Resolve user
        scope['user'] = await get_user_from_jwt_token(token) if token else AnonymousUser()

        return await super().__call__(scope, receive, send)


def JWTAuthMiddlewareStack(inner):
    """Convenience wrapper."""
    return JWTAuthMiddleware(inner)

