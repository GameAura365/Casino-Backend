"""
Game Repository.
Encapsulates database access for Game models.
"""
from django.db.models import Q
from apps.games.models import Game
from core.exceptions import EntityNotFoundException


class GameRepository:
    """Repository handling Game queries."""

    @classmethod
    def get_all(cls, status_filter: str = None, game_type: str = None, search_query: str = None, is_active: bool = None):
        qs = Game.objects.all()
        if status_filter:
            qs = qs.filter(status__iexact=status_filter.strip())
        if is_active is not None:
            qs = qs.filter(is_active=is_active)
        if game_type:
            qs = qs.filter(game_type__iexact=game_type.strip())
        if search_query:
            q = search_query.strip()
            qs = qs.filter(
                Q(title__icontains=q) |
                Q(slug__icontains=q) |
                Q(description__icontains=q)
            )
        return qs.order_by('title')

    @classmethod
    def get_active_playable(cls, game_type: str = None, search_query: str = None):
        qs = Game.objects.filter(is_active=True, status=Game.Status.ACTIVE)
        if game_type:
            qs = qs.filter(game_type__iexact=game_type.strip())
        if search_query:
            q = search_query.strip()
            qs = qs.filter(
                Q(title__icontains=q) |
                Q(slug__icontains=q) |
                Q(description__icontains=q)
            )
        return qs.order_by('title')

    @classmethod
    def get_by_id_or_slug(cls, identifier: int | str) -> Game:
        if isinstance(identifier, int) or (isinstance(identifier, str) and identifier.isdigit()):
            game = Game.objects.filter(id=int(identifier)).first()
        else:
            game = Game.objects.filter(slug=str(identifier).strip()).first()

        if not game:
            raise EntityNotFoundException(message=f"Game '{identifier}' not found.")
        return game

