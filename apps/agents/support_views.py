"""
Views for User-to-Agent Support Requests.
Allows end-users to submit support requests with their name, mobile number, and subject,
and allows their managing Agent to view and update them in the Agent Panel.
"""
import logging
from django.db.models import Q
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from core.utils import standard_response
from .models import UserSupportRequest

logger = logging.getLogger('apps.agents')


def _serialize_support_request(obj: UserSupportRequest) -> dict:
    created_iso = obj.created_at.isoformat() if obj.created_at else ''
    updated_iso = obj.updated_at.isoformat() if obj.updated_at else created_iso
    desc = obj.description or (
        f"Callback / Support requested by {obj.user_name} ({obj.mobile_number})"
        + (f" — Preferred time: {obj.preferred_time}" if obj.preferred_time else "")
    )
    timeline = [
        {
            'id': f"tl-{obj.id}-open",
            'status': 'open',
            'timestamp': created_iso,
            'actor': obj.user_name,
            'note': f"Submitted subject: {obj.subject}",
        }
    ]
    if obj.status != UserSupportRequest.Status.OPEN:
        timeline.append(
            {
                'id': f"tl-{obj.id}-{obj.status}",
                'status': obj.status,
                'timestamp': updated_iso,
                'actor': obj.agent.username if obj.agent else 'Agent',
                'note': obj.agent_note or f"Status updated to {obj.status}",
            }
        )

    comments = []
    if obj.agent_note:
        comments.append(
            {
                'id': f"c-{obj.id}-note",
                'ticketId': obj.ticket_id,
                'author': obj.agent.username if obj.agent else 'Agent',
                'authorRole': 'agent',
                'content': obj.agent_note,
                'createdAt': updated_iso,
            }
        )

    return {
        'id': obj.ticket_id,
        'ticket_id': obj.ticket_id,
        'user_id': obj.user_id,
        'userName': obj.user_name,
        'user_name': obj.user_name,
        'phone': obj.mobile_number,
        'mobile_number': obj.mobile_number,
        'title': obj.subject,
        'subject': obj.subject,
        'description': desc,
        'preferredTime': obj.preferred_time,
        'category': 'account',
        'priority': 'medium',
        'status': obj.status,
        'agentNote': obj.agent_note,
        'createdAt': created_iso,
        'created_at': created_iso,
        'updatedAt': updated_iso,
        'timeline': timeline,
        'comments': comments,
    }


class UserSupportRequestListCreateView(APIView):
    """
    GET  /api/user/support-requests/  - List authenticated user's support requests
    POST /api/user/support-requests/  - Submit a support request (user name, mobile, subject) to managing agent
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = UserSupportRequest.objects.filter(user=request.user).select_related('agent').order_by('-created_at')
        items = [_serialize_support_request(obj) for obj in qs]
        return standard_response(
            data={'requests': items, 'tickets': items},
            message='Support requests retrieved successfully.',
            status_code=status.HTTP_200_OK,
        )

    def post(self, request):
        user = request.user
        subject = (request.data.get('subject') or request.data.get('title') or '').strip()
        if not subject:
            return standard_response(
                success=False,
                message='Subject is required.',
                errors={'subject': ['Please enter a subject for your request.']},
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        user_name = (
            request.data.get('user_name')
            or request.data.get('userName')
            or request.data.get('name')
            or user.name
            or user.username
        ).strip()
        mobile_number = (
            request.data.get('mobile_number')
            or request.data.get('phone')
            or request.data.get('mobile')
            or user.phone
            or ''
        ).strip()
        description = (request.data.get('description') or request.data.get('message') or '').strip()
        preferred_time = (request.data.get('preferred_time') or request.data.get('preferredTime') or '').strip()

        agent = None
        try:
            if hasattr(user, 'user_profile') and user.user_profile and user.user_profile.agent:
                agent = user.user_profile.agent
        except Exception:
            agent = None

        obj = UserSupportRequest.objects.create(
            user=user,
            agent=agent,
            user_name=user_name[:150],
            mobile_number=mobile_number[:20],
            subject=subject[:255],
            description=description,
            preferred_time=preferred_time[:100],
        )

        if agent is not None:
            try:
                from apps.notifications.services import NotificationService
                NotificationService.create_notification(
                    recipient=agent,
                    title=f"New Support Subject from {obj.user_name}",
                    message=f"{obj.user_name} ({obj.mobile_number}): {obj.subject}",
                    notification_type='SYSTEM',
                    data={
                        'ticket_id': obj.ticket_id,
                        'user_name': obj.user_name,
                        'mobile_number': obj.mobile_number,
                        'subject': obj.subject,
                    },
                )
            except Exception as exc:
                logger.warning("Failed to create support notification for agent %s: %s", agent.id, exc)

        logger.info(
            "[SUPPORT REQUEST] ticket=%s user=%s (%s) agent=%s subject=%s",
            obj.ticket_id,
            obj.user_name,
            obj.mobile_number,
            agent.username if agent else 'UNASSIGNED',
            obj.subject,
        )

        payload = _serialize_support_request(obj)
        return standard_response(
            data={'request': payload, 'ticket': payload},
            message='Support request submitted to your agent successfully.',
            status_code=status.HTTP_201_CREATED,
        )


class AgentSupportRequestListView(APIView):
    """
    GET /api/agent/support-requests/
    Lists support requests submitted by users managed by the authenticated Agent.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        user = request.user
        role = getattr(user, 'role', None)
        if role not in ('AGENT', 'ADMIN') and not getattr(user, 'is_superuser', False):
            return standard_response(
                success=False,
                message='Only agents or admins can view agent support requests.',
                status_code=status.HTTP_403_FORBIDDEN,
            )

        if role == 'ADMIN' or getattr(user, 'is_superuser', False):
            qs = UserSupportRequest.objects.select_related('user', 'agent').order_by('-created_at')
        else:
            qs = (
                UserSupportRequest.objects.filter(
                    Q(agent=user) | Q(user__user_profile__agent=user)
                )
                .select_related('user', 'agent')
                .order_by('-created_at')
            )

        items = [_serialize_support_request(obj) for obj in qs]
        return standard_response(
            data={'tickets': items, 'requests': items},
            message='Support requests retrieved successfully.',
            status_code=status.HTTP_200_OK,
        )


class AgentSupportRequestStatusUpdateView(APIView):
    """
    PATCH/POST /api/agent/support-requests/<ticket_id>/status/
    Updates the status (open, in_progress, resolved, closed) and optional note.
    """
    permission_classes = [IsAuthenticated]

    def patch(self, request, ticket_id):
        return self._update(request, ticket_id)

    def post(self, request, ticket_id):
        return self._update(request, ticket_id)

    def _update(self, request, ticket_id):
        user = request.user
        role = getattr(user, 'role', None)
        if role not in ('AGENT', 'ADMIN') and not getattr(user, 'is_superuser', False):
            return standard_response(
                success=False,
                message='Only agents or admins can update support requests.',
                status_code=status.HTTP_403_FORBIDDEN,
            )

        qs = UserSupportRequest.objects.select_related('user', 'agent')
        if role == 'AGENT' and not getattr(user, 'is_superuser', False):
            qs = qs.filter(Q(agent=user) | Q(user__user_profile__agent=user))

        obj = qs.filter(ticket_id=ticket_id).first()
        if not obj:
            return standard_response(
                success=False,
                message='Support request not found.',
                status_code=status.HTTP_404_NOT_FOUND,
            )

        new_status = (request.data.get('status') or '').strip().lower()
        valid_statuses = {c[0] for c in UserSupportRequest.Status.choices}
        if new_status not in valid_statuses:
            return standard_response(
                success=False,
                message=f"Invalid status. Must be one of: {', '.join(sorted(valid_statuses))}.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        note = (request.data.get('note') or request.data.get('agent_note') or '').strip()
        obj.status = new_status
        if note:
            obj.agent_note = note
        obj.save(update_fields=['status', 'agent_note', 'updated_at'])

        logger.info(
            "[SUPPORT UPDATE] ticket=%s status=%s agent=%s",
            obj.ticket_id,
            obj.status,
            user.username,
        )

        payload = _serialize_support_request(obj)
        return standard_response(
            data={'ticket': payload, 'request': payload},
            message='Support request status updated successfully.',
            status_code=status.HTTP_200_OK,
        )
