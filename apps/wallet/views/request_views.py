"""
Coin Purchase & Selling Request Views.
Thin controller layer handling requests and responses for coin purchases and redemptions.
"""
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated

from core.utils import standard_response
from core.permissions import IsAgentRole, IsUserRole
from apps.wallet.serializers import (
    CoinPurchaseRequestSerializer,
    CoinSellingRequestSerializer,
)
from apps.wallet.services import CoinPurchaseService, CoinSellingService
from apps.wallet.repositories import RequestRepository


class UserCoinPurchaseRequestView(APIView):
    """Player coin purchase request submission and listing."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        status_filter = request.query_params.get('status')
        search_query = request.query_params.get('search')
        requests = CoinPurchaseService.get_requests(request.user, status_filter=status_filter, search_query=search_query)
        serializer = CoinPurchaseRequestSerializer(requests, many=True)
        return standard_response(data=serializer.data, message="Purchase requests retrieved")

    def post(self, request):
        req = CoinPurchaseService.submit_request(request.user, request.data)
        serializer = CoinPurchaseRequestSerializer(req)
        return standard_response(
            data=serializer.data,
            message="Coin purchase request submitted successfully",
            status_code=status.HTTP_201_CREATED,
        )


class UserCoinSellingRequestView(APIView):
    """Player coin cash-out / selling request submission and listing."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        status_filter = request.query_params.get('status')
        search_query = request.query_params.get('search')
        requests = CoinSellingService.get_requests(request.user, status_filter=status_filter, search_query=search_query)
        serializer = CoinSellingRequestSerializer(requests, many=True)
        return standard_response(data=serializer.data, message="Selling requests retrieved")

    def post(self, request):
        req = CoinSellingService.submit_request(request.user, request.data)
        serializer = CoinSellingRequestSerializer(req)
        return standard_response(
            data=serializer.data,
            message="Coin selling request submitted successfully",
            status_code=status.HTTP_201_CREATED,
        )


class AgentUserCoinRequestsView(APIView):
    """Returns requests submitted to an agent."""
    permission_classes = [IsAuthenticated, IsAgentRole]

    def get(self, request):
        req_type = request.query_params.get('type', 'BUY').upper()
        purchases, sellings = RequestRepository.get_agent_user_requests(request.user)

        if req_type == 'SELL':
            data = CoinSellingRequestSerializer(sellings, many=True).data
        elif req_type == 'ALL':
            data = {
                "buy_requests": CoinPurchaseRequestSerializer(purchases, many=True).data,
                "sell_requests": CoinSellingRequestSerializer(sellings, many=True).data,
            }
        else:
            data = CoinPurchaseRequestSerializer(purchases, many=True).data

        return standard_response(data=data, message="Agent user coin requests retrieved")


class AgentApproveUserCoinRequestView(APIView):
    """Agent approves a user coin request."""
    permission_classes = [IsAuthenticated, IsAgentRole]

    def post(self, request, request_id):
        req_type = request.data.get('type', 'BUY').upper()
        remarks = request.data.get('remarks', '')

        if req_type == 'SELL' or str(request_id).startswith('USR'):
            req, _, _ = CoinSellingService.approve_request(
                request_id=request_id,
                agent_user=request.user,
                agent_remarks=remarks,
            )
            data = CoinSellingRequestSerializer(req).data
        else:
            req, _, _ = CoinPurchaseService.approve_request(
                request_id=request_id,
                agent_user=request.user,
                agent_remarks=remarks,
            )
            data = CoinPurchaseRequestSerializer(req).data

        return standard_response(data=data, message="Request approved successfully")


class AgentRejectUserCoinRequestView(APIView):
    """Agent rejects a user coin request."""
    permission_classes = [IsAuthenticated, IsAgentRole]

    def post(self, request, request_id):
        req_type = request.data.get('type', 'BUY').upper()
        remarks = request.data.get('remarks', '')

        if req_type == 'SELL' or str(request_id).startswith('USR'):
            req = CoinSellingService.reject_request(
                request_id=request_id,
                agent_user=request.user,
                agent_remarks=remarks,
            )
            data = CoinSellingRequestSerializer(req).data
        else:
            req = CoinPurchaseService.reject_request(
                request_id=request_id,
                agent_user=request.user,
                agent_remarks=remarks,
            )
            data = CoinPurchaseRequestSerializer(req).data

        return standard_response(data=data, message="Request rejected successfully")

