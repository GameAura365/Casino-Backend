"""
Comprehensive tests for synchronized Dragon Tiger 2s Deal Now + 18s Game Timer,
side-wise live bet coin aggregation, Casino Manager result declaration window (> 2s),
security validations, and WebSocket reconnection state recovery.
"""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch

from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from apps.games.dragon_tiger.constants import (
    DEAL_NOW_COUNTDOWN_SECONDS,
    GAME_TIMER_SECONDS,
    DragonTigerRoundStatus,
)
from apps.games.dragon_tiger.models import DragonTigerBet, DragonTigerRoom, DragonTigerRound
from apps.games.dragon_tiger.services import DragonTigerSettlementService, DragonTigerSyncService
from apps.wallet.services.wallet_service import WalletService
from config.asgi import application

User = get_user_model()


class DragonTigerSyncAndManagerTests(TransactionTestCase):
    """End-to-end backend verification for synchronized timer, bets, and manager declaration."""

    def setUp(self):
        self.client = APIClient()
        self.user1 = User.objects.create_user(
            username='dt_sync_u1',
            email='dt_sync_u1@example.com',
            phone='9100000001',
            password='Password@123',
            role='USER',
        )
        self.user2 = User.objects.create_user(
            username='dt_sync_u2',
            email='dt_sync_u2@example.com',
            phone='9100000002',
            password='Password@123',
            role='USER',
        )
        self.user3 = User.objects.create_user(
            username='dt_sync_u3',
            email='dt_sync_u3@example.com',
            phone='9100000003',
            password='Password@123',
            role='USER',
        )
        self.manager = User.objects.create_user(
            username='dt_sync_mgr',
            email='dt_sync_mgr@example.com',
            phone='9100000004',
            password='Password@123',
            role='MANAGER',
        )
        self.admin = User.objects.create_user(
            username='dt_sync_adm',
            email='dt_sync_adm@example.com',
            phone='9100000005',
            password='Password@123',
            role='ADMIN',
            is_staff=True,
        )

        for u in (self.user1, self.user2, self.user3):
            WalletService.credit_coins(
                user=u,
                amount=Decimal('5000.00'),
                category='ADMIN_CREDIT',
                reference_id=f'TEST-INIT-{u.id}',
                description='Test initial balance',
            )

        self.room = DragonTigerRoom.objects.create(
            room_name='Sync Test Table',
            min_bet=Decimal('10.00'),
            max_bet=Decimal('50000.00'),
        )

    def _enter_room(self, user):
        self.client.force_authenticate(user=user)
        resp = self.client.post('/api/v1/dragon-tiger/enter-room/', {'room_id': self.room.id}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        return resp.data['data']

    def _confirm_bet(self, user, round_id, selection, amount, client_request_id=''):
        self.client.force_authenticate(user=user)
        payload = {
            'room_id': self.room.id,
            'round_id': round_id,
            'selection': selection,
            'bet_amount': amount,
        }
        if client_request_id:
            payload['client_request_id'] = client_request_id
        return self.client.post('/api/v1/dragon-tiger/confirm-bet/', payload, format='json')

    def test_1_and_2_single_and_multi_user_bet_aggregation_and_duplicate_guard(self):
        room_data = self._enter_room(self.user1)
        round_id = room_data['round_id']

        # User 1 places 100 on TIGER (with idempotency key)
        r1 = self._confirm_bet(self.user1, round_id, 'TIGER', 100, client_request_id='req-u1-100')
        self.assertEqual(r1.status_code, status.HTTP_201_CREATED)

        # Duplicate retry with same client_request_id must NOT double-count
        r1_dup = self._confirm_bet(self.user1, round_id, 'TIGER', 100, client_request_id='req-u1-100')
        self.assertEqual(r1_dup.status_code, status.HTTP_201_CREATED)
        self.assertTrue(r1_dup.data['data'].get('duplicate_prevented'))

        # User 2 places 200 on TIGER
        r2 = self._confirm_bet(self.user2, round_id, 'TIGER', 200)
        self.assertEqual(r2.status_code, status.HTTP_201_CREATED)

        # User 3 places 150 on DRAGON
        r3 = self._confirm_bet(self.user3, round_id, 'DRAGON', 150)
        self.assertEqual(r3.status_code, status.HTTP_201_CREATED)

        # Manager fetches live state
        self.client.force_authenticate(user=self.manager)
        mgr_resp = self.client.get(f'/api/admin/casino/live-state/?room_id={self.room.id}&round_id={round_id}')
        self.assertEqual(mgr_resp.status_code, status.HTTP_200_OK)
        snap = mgr_resp.data['data']

        self.assertEqual(snap['tiger_coins'], 300.0)
        self.assertEqual(snap['tiger_bets'], 2)
        self.assertEqual(snap['dragon_coins'], 150.0)
        self.assertEqual(snap['dragon_bets'], 1)
        self.assertEqual(snap['tie_coins'], 0.0)
        self.assertEqual(snap['total_coins'], 450.0)
        self.assertEqual(snap['total_bets'], 3)

        # Settle round -> next round totals reset to 0 while historical bets remain intact
        settlement = DragonTigerSettlementService.settle_round(self.room.id, round_id, user=self.user1)
        next_round_id = settlement['next_round']['round_id']
        next_resp = self.client.get(f'/api/admin/casino/live-state/?room_id={self.room.id}&round_id={next_round_id}')
        self.assertEqual(next_resp.data['data']['total_coins'], 0.0)
        self.assertEqual(DragonTigerBet.objects.filter(round_id=round_id).count(), 3)

    @patch.object(DragonTigerSyncService, '_ensure_timer_thread', return_value=None)
    def test_3_timer_sync_deal_now_2s_and_game_timer_18s(self, _mock_thread):
        room_data = self._enter_room(self.user1)
        round_id = room_data['round_id']
        self._confirm_bet(self.user1, round_id, 'DRAGON', 100)

        self.client.force_authenticate(user=self.user1)
        deal_resp = self.client.post(
            '/api/v1/dragon-tiger/deal-now/',
            {'room_id': self.room.id, 'round_id': round_id},
            format='json',
        )
        self.assertEqual(deal_resp.status_code, status.HTTP_200_OK)
        d = deal_resp.data['data']
        self.assertEqual(d['phase'], 'deal_countdown')
        self.assertEqual(d['deal_now_duration_seconds'], DEAL_NOW_COUNTDOWN_SECONDS)
        self.assertEqual(d['game_duration_seconds'], GAME_TIMER_SECONDS)
        self.assertFalse(d['can_declare_result'])

        # Duplicate deal-now does NOT restart timer
        deal_dup = self.client.post(
            '/api/v1/dragon-tiger/deal-now/',
            {'room_id': self.room.id, 'round_id': round_id},
            format='json',
        )
        self.assertEqual(deal_dup.status_code, status.HTTP_200_OK)
        self.assertTrue(deal_dup.data['data']['already_started'])

        # Simulate t = +2s (2s start delay finishes -> 15s manager declare window opens, 18s left for user of 20s)
        rd = DragonTigerRound.objects.get(id=round_id)
        t0 = rd.deal_now_started_at
        snap_before_2s = DragonTigerSyncService.build_round_snapshot(
            self.room, rd, now=t0 + timedelta(seconds=1)
        )
        self.assertFalse(snap_before_2s['visible_in_manager'])
        self.assertFalse(snap_before_2s['can_declare_result'])

        snap_2s = DragonTigerSyncService.build_round_snapshot(
            self.room, rd, now=t0 + timedelta(seconds=2)
        )
        self.assertEqual(snap_2s['phase'], 'game_timer')
        self.assertTrue(snap_2s['visible_in_manager'])
        self.assertEqual(snap_2s['manager_remaining_seconds'], 15)
        self.assertEqual(snap_2s['user_remaining_seconds'], 18)
        self.assertTrue(snap_2s['can_declare_result'])

        # Check at elapsed 4s, 10s, 16s, 17s (manager 15s closed), 19s, 20s (user timer ends)
        for elapsed, expected_user_rem, expected_mgr_rem, expected_can_declare in [
            (4, 16, 13, True),
            (10, 10, 7, True),
            (16, 4, 1, True),
            (17, 3, 0, False),
            (19, 1, 0, False),
            (20, 0, 0, False),
        ]:
            rd.refresh_from_db()
            snap = DragonTigerSyncService.build_round_snapshot(
                self.room, rd, now=t0 + timedelta(seconds=elapsed)
            )
            self.assertEqual(snap['user_remaining_seconds'], expected_user_rem)
            self.assertEqual(snap['manager_remaining_seconds'], expected_mgr_rem)
            self.assertEqual(snap['can_declare_result'], expected_can_declare)

        # Verify /api/casino-manager/live-engines/ returns individual user bets & timer
        rd.deal_now_started_at = timezone.now() - timedelta(seconds=5)
        rd.game_started_at = rd.deal_now_started_at + timedelta(seconds=2)
        rd.declaration_deadline = rd.game_started_at + timedelta(seconds=15)
        rd.declaration_locked = False
        rd.save(update_fields=['deal_now_started_at', 'game_started_at', 'declaration_deadline', 'declaration_locked'])

        self.client.force_authenticate(user=self.manager)
        eng_resp = self.client.get('/api/casino-manager/live-engines/')
        self.assertEqual(eng_resp.status_code, status.HTTP_200_OK)
        dt_engine = next(e for e in eng_resp.data['data']['engines'] if e['id'] == 'dragon-tiger')
        self.assertEqual(dt_engine['phase'], 'LIVE')
        self.assertTrue(dt_engine['canDeclare'])
        self.assertEqual(dt_engine['userBets'][0]['username'], 'dt_sync_u1')
        self.assertEqual(dt_engine['userBets'][0]['selection'], 'Dragon')

        decl_eng = self.client.post(
            '/api/casino-manager/live-engines/dragon-tiger/declare/',
            {'winning_side': 'Tiger', 'round_id': rd.id},
            format='json',
        )
        self.assertEqual(decl_eng.status_code, status.HTTP_200_OK)
        self.assertEqual(decl_eng.data['data']['declared_winner'], 'Tiger')

    @patch.object(DragonTigerSyncService, '_ensure_timer_thread', return_value=None)
    def test_4_and_5_manager_declaration_window_and_security(self, _mock_thread):
        room_data = self._enter_room(self.user1)
        round_id = room_data['round_id']
        self._confirm_bet(self.user1, round_id, 'DRAGON', 100)

        self.client.force_authenticate(user=self.user1)
        self.client.post('/api/v1/dragon-tiger/deal-now/', {'room_id': self.room.id, 'round_id': round_id}, format='json')

        # Move timestamps back by 8s so we are at 6s into the 15s declaration window (valid!)
        rd = DragonTigerRound.objects.get(id=round_id)
        now = timezone.now()
        rd.deal_now_started_at = now - timedelta(seconds=8)
        rd.game_started_at = now - timedelta(seconds=6)
        rd.declaration_deadline = rd.game_started_at + timedelta(seconds=15)
        rd.save(update_fields=['deal_now_started_at', 'game_started_at', 'declaration_deadline'])

        # Unauthorized regular user cannot declare
        self.client.force_authenticate(user=self.user1)
        unauth_resp = self.client.post(
            f'/api/admin/casino/rooms/DRAGON_TIGER/{self.room.id}/declare/',
            {'round_id': round_id, 'winning_side': 'TIGER'},
            format='json',
        )
        self.assertEqual(unauth_resp.status_code, status.HTTP_403_FORBIDDEN)

        # Invalid side rejected
        self.client.force_authenticate(user=self.manager)
        invalid_resp = self.client.post(
            f'/api/admin/casino/rooms/DRAGON_TIGER/{self.room.id}/declare/',
            {'round_id': round_id, 'winning_side': 'INVALID'},
            format='json',
        )
        self.assertEqual(invalid_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Valid manager declaration within window succeeds
        ok_resp = self.client.post(
            f'/api/admin/casino/rooms/DRAGON_TIGER/{self.room.id}/declare/',
            {'round_id': round_id, 'winning_side': 'TIGER'},
            format='json',
        )
        self.assertEqual(ok_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(ok_resp.data['data']['admin_result'], 'TIGER')

        # Duplicate declaration rejected
        dup_resp = self.client.post(
            f'/api/admin/casino/rooms/DRAGON_TIGER/{self.room.id}/declare/',
            {'round_id': round_id, 'winning_side': 'DRAGON'},
            format='json',
        )
        self.assertEqual(dup_resp.status_code, status.HTTP_400_BAD_REQUEST)

        # Test late declaration rejection (<= 2 seconds remaining) on a fresh round
        room_data2 = self._enter_room(self.user2)
        round2_id = room_data2['round_id']
        self._confirm_bet(self.user2, round2_id, 'TIGER', 100)
        self.client.force_authenticate(user=self.user2)
        self.client.post('/api/v1/dragon-tiger/deal-now/', {'room_id': self.room.id, 'round_id': round2_id}, format='json')

        rd2 = DragonTigerRound.objects.get(id=round2_id)
        now2 = timezone.now()
        # 17 seconds elapsed -> 15s declaration window expired (final 3s lockout!)
        rd2.deal_now_started_at = now2 - timedelta(seconds=17)
        rd2.game_started_at = now2 - timedelta(seconds=15)
        rd2.declaration_deadline = rd2.game_started_at + timedelta(seconds=15)
        rd2.save(update_fields=['deal_now_started_at', 'game_started_at', 'declaration_deadline'])

        self.client.force_authenticate(user=self.manager)
        late_resp = self.client.post(
            f'/api/admin/casino/rooms/DRAGON_TIGER/{self.room.id}/declare/',
            {'round_id': round2_id, 'winning_side': 'DRAGON'},
            format='json',
        )
        self.assertEqual(late_resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_6_websocket_reconnection_state_recovery(self):
        room_data = self._enter_room(self.user1)
        round_id = room_data['round_id']
        self._confirm_bet(self.user1, round_id, 'TIGER', 250)

        async def _check_ws():
            user_comm = WebsocketCommunicator(application, f"/ws/dragon-tiger/{self.room.id}/")
            connected, _ = await user_comm.connect()
            self.assertTrue(connected)
            msg = await user_comm.receive_json_from()
            self.assertEqual(msg['type'], 'round_state')
            self.assertEqual(msg['round_id'], round_id)
            self.assertEqual(msg['tiger_coins'], 250.0)
            await user_comm.disconnect()

            mgr_comm = WebsocketCommunicator(application, "/ws/casino-manager/live/")
            connected_m, _ = await mgr_comm.connect()
            self.assertTrue(connected_m)
            msg_m = await mgr_comm.receive_json_from()
            self.assertEqual(msg_m['type'], 'round_state')
            self.assertEqual(msg_m['tiger_coins'], 250.0)
            await mgr_comm.send_json_to({'action': 'get_state', 'room_id': self.room.id})
            msg_sync = await mgr_comm.receive_json_from()
            self.assertEqual(msg_sync['type'], 'round_state')
            self.assertEqual(msg_sync['total_coins'], 250.0)
            await mgr_comm.disconnect()

        async_to_sync(_check_ws)()

