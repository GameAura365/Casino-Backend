"""
Session Settlement Service.
Handles game match finalization, prize pot calculation, rake deduction, and coin transfers.
"""
from apps.game_sessions.settlement_service import CoinSettlementService as LegacySettlementService


class SettlementService:
    """Service handling game session settlement and winner payouts."""

    @classmethod
    def settle_game(cls, session_identifier, outcome_type="WIN", winner_id=None, **kwargs):
        return LegacySettlementService.settle_game_session(
            session_identifier=session_identifier,
            outcome_type=outcome_type,
            winner_id=winner_id,
            **kwargs
        )
