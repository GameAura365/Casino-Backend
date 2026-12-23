"""API root, version, section discovery, and login-routing helper views.

Prevents bare prefix routes such as ``/api/``, ``/api/v1/``, ``/api/wallets/``,
and ``/api/login/`` from returning opaque HTML 404 responses when inspected in
a browser or API client while preserving all existing endpoint behavior.
"""
from django.http import JsonResponse
from django.urls import path
from django.views.decorators.csrf import csrf_exempt

LOGIN_ENDPOINTS = {
    'user': '/api/user/login/',
    'user_aliases': ['/api/users/login/', '/api/auth/login/', '/api/accounts/login/user/'],
    'admin': '/api/admin/login/',
    'admin_alias': '/api/accounts/login/admin/',
    'agent': '/api/agent/login/',
    'agent_alias': '/api/accounts/login/agent/',
    'casino_manager': '/api/casino-manager/login/',
    'jwt_token': '/api/auth/token/',
    'jwt_refresh': '/api/auth/token/refresh/',
    'jwt_verify': '/api/auth/token/verify/',
}

API_SECTIONS = {
    'accounts': {
        'title': 'Accounts & Authentication',
        'description': 'Role-based authentication, registration, profile, and password management.',
        'endpoints': [
            'POST /api/accounts/login/user/',
            'POST /api/accounts/login/agent/',
            'POST /api/accounts/login/admin/',
            'POST /api/accounts/register/user/',
            'POST /api/accounts/register/agent/',
            'POST /api/accounts/token/refresh/',
            'GET/PATCH /api/accounts/profile/',
        ],
    },
    'admin': {
        'title': 'Admin Portal APIs',
        'description': 'Admin login and management of users, agents, managers, rooms, banners, and casino operations.',
        'endpoints': [
            'POST /api/admin/login/',
            'GET /api/admin/users/',
            'POST /api/admin/users/create/',
            'GET /api/admin/agents/',
            'GET/POST /api/admin/managers/',
            'GET /api/admin/coin-requests/',
            'GET/POST /api/admin/rooms/',
            'GET/POST /api/admin/banners/',
            'GET /api/admin/notifications/',
            'GET /api/admin/commissions/',
            'GET /api/admin/support-requests/',
            'GET /api/admin/casino/analytics/',
        ],
    },
    'agent': {
        'title': 'Agent Portal APIs',
        'description': 'Agent authentication, downline user management, coin requests, commissions, and support.',
        'endpoints': [
            'POST /api/agent/login/',
            'GET /api/agent/profile/',
            'GET /api/agent/wallet/balance/',
            'GET/POST /api/agent/users/',
            'GET/POST /api/agent/coin-requests/',
            'GET /api/agent/user-coin-requests/',
            'GET /api/agent/commissions/',
            'GET /api/agent/notifications/',
            'GET /api/agent/password-requests/',
            'GET /api/agent/support-requests/',
        ],
    },
    'agents': {
        'title': 'Agents Legacy Namespace',
        'description': 'Agent management endpoints also exposed under /api/agent/ and /api/admin/agents/.',
        'endpoints': [
            'GET /api/agents/admin/',
            'POST /api/agents/auth/login/',
            'POST /api/agents/seamless-token/',
        ],
    },
    'auth': {
        'title': 'Authentication & JWT Tokens',
        'description': 'User login and SimpleJWT token obtain/refresh/verify endpoints.',
        'endpoints': [
            'POST /api/auth/login/',
            'POST /api/auth/token/',
            'POST /api/auth/token/refresh/',
            'POST /api/auth/token/verify/',
            'POST /api/auth/seamless-token/',
        ],
    },
    'banners': {
        'title': 'Hero & CMS Banners',
        'description': 'Public hero banners and admin banner management.',
        'endpoints': [
            'GET /api/banners/hero/',
            'GET/POST /api/banners/admin/',
        ],
    },
    'casino-manager': {
        'title': 'Casino Manager Portal APIs',
        'description': 'Casino manager login, game limits/toggles, rooms, and live result declaration.',
        'endpoints': [
            'POST /api/casino-manager/login/',
            'GET /api/casino-manager/games/',
            'GET /api/casino-manager/rooms/',
            'GET /api/casino-manager/live-engines/',
        ],
    },
    'game': {
        'title': 'Andar Bahar Direct Game APIs',
        'description': 'Direct Andar Bahar round creation and bet updates.',
        'endpoints': [
            'POST /api/game/create/',
            'POST /api/game/<game_id>/update-bet/',
            'GET /api/game/<game_id>/',
            'GET /api/game/<game_id>/result/',
        ],
    },
    'game-sessions': {
        'title': 'Game Sessions & Audit',
        'description': 'Player game session tracking and activity history.',
        'endpoints': [
            'GET /api/user/game-activity/',
            'GET /api/game-sessions/',
        ],
    },
    'lucky7': {
        'title': 'Lucky 7 Game APIs',
        'description': 'Lucky 7 bet placement and history.',
        'endpoints': [
            'POST /api/lucky7/place-bet/',
            'GET /api/lucky7/history/',
        ],
    },
    'matches': {
        'title': 'Match Rooms',
        'description': 'Versioned match room endpoints.',
        'endpoints': ['GET /api/v1/matches/'],
    },
    'matka': {
        'title': 'Satta Matka & Deluxe Matka APIs',
        'description': 'Markets, results, configs, user betting, and deluxe management.',
        'endpoints': [
            'GET /api/matka/featured/',
            'GET /api/matka/markets/',
            'GET /api/matka/results/',
            'GET /api/matka/configs/',
            'GET /api/matka/bets/',
            'POST /api/matka/place-bet/',
            'GET /api/matka/deluxe/',
            'GET/POST /api/matka/deluxe/manage/',
        ],
    },
    'rummy': {
        'title': 'Rummy APIs',
        'description': 'Rummy rooms, buy-in, draw/discard/declare actions, 2-BOT-1-USER match plan, and wallet.',
        'endpoints': [
            'GET /api/rummy/rooms/',
            'GET /api/rummy/match-plan/',
            'POST /api/rummy/table/buy-in/',
            'POST /api/rummy/table/action/',
            'POST /api/rummy/table/check-declare/',
            'GET /api/rummy/wallet/balance/',
        ],
    },
    'sports': {
        'title': 'Sports, Betfair Vendor & Live Streaming APIs',
        'description': 'Cricket/Football/Tennis/Horse Racing/Greyhound feeds, 12 Betfair Vendor endpoints, stream sessions, and sports betting.',
        'endpoints': [
            'GET /api/sports/providers/status/',
            'GET /api/sports/cricket/',
            'GET /api/sports/football/',
            'GET /api/sports/tennis/',
            'GET /api/sports/horse-racing/',
            'GET /api/sports/greyhound/',
            'GET /api/sports/vendor/events/',
            'GET /api/sports/vendor/racing/series/?sportId=7',
            'GET /api/sports/events/',
            'GET /api/sports/events/<event_id>/stream/',
            'GET /api/sports/bets/',
            'POST /api/sports/bets/place/',
            'POST /api/sports/bets/settle/',
        ],
    },
    'teenpatti': {
        'title': 'Enterprise Teen Patti APIs',
        'description': 'Teen Patti rooms and table gameplay actions.',
        'endpoints': [
            'GET /api/teenpatti/rooms/',
        ],
    },
    'transactions': {
        'title': 'Transactions Ledger APIs',
        'description': 'Authenticated user transaction history.',
        'endpoints': [
            'GET /api/transactions/history/',
        ],
    },
    'user': {
        'title': 'User Portal APIs',
        'description': 'Player login, profile, wallet balance, buy/sell coins, game activity, and support.',
        'endpoints': [
            'POST /api/user/login/',
            'GET/PATCH /api/user/profile/',
            'GET /api/user/wallet/balance/',
            'GET/POST /api/user/buy-coins/',
            'GET/POST /api/user/sell-coins/',
            'GET /api/user/game-activity/',
            'GET/POST /api/user/support-requests/',
        ],
    },
    'users': {
        'title': 'Users Alias Namespace',
        'description': 'User login alias and v1 users endpoints.',
        'endpoints': [
            'POST /api/users/login/',
            'GET /api/v1/users/',
        ],
    },
    'wallets': {
        'title': 'Wallets & Coin Requests APIs',
        'description': 'Wallet balance, ledger transactions, deposit/purchase, and withdrawal/selling requests.',
        'endpoints': [
            'GET /api/wallets/balance/',
            'GET /api/wallets/transactions/',
            'GET/POST /api/wallets/purchase-requests/',
            'GET/POST /api/wallets/selling-requests/',
            'POST /api/wallets/deposit-request/',
            'POST /api/wallets/withdraw-request/',
        ],
    },
}

V1_SECTIONS = {
    'users': '/api/v1/users/',
    'wallet': '/api/v1/wallet/',
    'games': '/api/v1/games/',
    'dragon_tiger': '/api/v1/dragon-tiger/',
    'andhra_bhar': '/api/v1/andhra-bhar/',
    'lucky_7': '/api/v1/lucky-7/',
    'teenpatti': '/api/v1/teenpatti/',
    'rummy': '/api/v1/rummy/',
    'matches': '/api/v1/matches/',
    'notifications': '/api/v1/notifications/',
}


def api_index_view(request):
    """Return a structured JSON index of available platform API groups."""
    return JsonResponse({
        'status': 'online',
        'platform': 'Multiplayer Coin Gaming Backend API',
        'version': '2.0.0',
        'health': '/api/health/',
        'versions': {'v1': '/api/v1/', 'v2': '/api/v2/'},
        'login_endpoints': LOGIN_ENDPOINTS,
        'public_sample_endpoints': [
            '/api/health/',
            '/api/games/',
            '/api/games/live-status/dragon-tiger/',
            '/api/matka/featured/',
            '/api/matka/markets/',
            '/api/rooms/hero-banners/',
            '/api/sports/providers/status/',
            '/api/sports/events/',
        ],
        'sections': {key: f'/api/{key}/' for key in API_SECTIONS},
        'note': 'Protected endpoints require an Authorization: Bearer <access_token> header.',
    })


def api_v1_index_view(request):
    """Return a structured JSON index for /api/v1/."""
    return JsonResponse({
        'status': 'online',
        'api_version': 'v1',
        'sections': V1_SECTIONS,
    })


@csrf_exempt
def login_guide_view(request):
    """Guide callers of /api/login/ to the role-specific POST login endpoints."""
    payload = {
        'success': request.method == 'GET',
        'message': (
            'Use a role-specific login endpoint with POST and JSON credentials '
            '(for example {"username": "...", "password": "..."}).'
        ),
        'login_endpoints': LOGIN_ENDPOINTS,
    }
    status_code = 200 if request.method == 'GET' else 400
    return JsonResponse(payload, status=status_code)


def _make_section_index_view(section_key):
    meta = API_SECTIONS[section_key]

    def _view(request):
        return JsonResponse({
            'status': 'online',
            'section': section_key,
            'title': meta['title'],
            'description': meta['description'],
            'endpoints': meta['endpoints'],
            'api_index': '/api/',
        })

    return _view


def build_api_discovery_urlpatterns():
    """Return URL patterns for /api/, /api/docs/, /api/login/, and /api/<section>/."""
    patterns = [
        path('api/', api_index_view, name='api-index'),
        path('api/docs/', api_index_view, name='api-docs-index'),
        path('api/endpoints/', api_index_view, name='api-endpoints-index'),
        path('api/login', login_guide_view, name='api-login-guide-noslash'),
        path('api/login/', login_guide_view, name='api-login-guide'),
    ]
    for section_key in API_SECTIONS:
        patterns.append(
            path(
                f'api/{section_key}/',
                _make_section_index_view(section_key),
                name=f'api-section-{section_key}',
            )
        )
    return patterns

