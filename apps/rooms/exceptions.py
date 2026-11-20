"""
Custom exceptions for Room Management domain.
"""
from rest_framework import status
from rest_framework.exceptions import APIException


class RoomException(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "A room error occurred."
    default_code = "room_error"


class RoomNotFoundException(APIException):
    status_code = status.HTTP_404_NOT_FOUND
    default_detail = "Room not found."
    default_code = "room_not_found"


class RoomFullException(RoomException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Room is full and cannot accept more players."
    default_code = "room_full"


class RoomNotWaitingException(RoomException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Room is not in WAITING state."
    default_code = "room_not_waiting"


class InvalidRoomPasswordException(RoomException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Invalid password/PIN for private room."
    default_code = "invalid_room_password"


class GameNotPlayableException(RoomException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "The selected game is currently not available for room creation."
    default_code = "game_not_playable"


class NotRoomHostException(RoomException):
    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "Only the room host or an administrator can perform this action."
    default_code = "not_room_host"


class AlreadyInRoomException(RoomException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "You are already an active participant in this room."
    default_code = "already_in_room"


class NotInRoomException(RoomException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "You are not an active participant in this room."
    default_code = "not_in_room"


class MinPlayersNotMetException(RoomException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Minimum player count requirement not met to start the game."
    default_code = "min_players_not_met"

