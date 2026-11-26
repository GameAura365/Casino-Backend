from django.contrib import admin
from .models import (
    TeenPattiRoom,
    TeenPattiRound,
    TeenPattiPlayer,
    TeenPattiBet,
    TeenPattiGameResult,
    TeenPattiSettlementLog,
    TeenPattiAuditLog,
)

admin.site.register(TeenPattiRoom)
admin.site.register(TeenPattiRound)
admin.site.register(TeenPattiPlayer)
admin.site.register(TeenPattiBet)
admin.site.register(TeenPattiGameResult)
admin.site.register(TeenPattiSettlementLog)
admin.site.register(TeenPattiAuditLog)

