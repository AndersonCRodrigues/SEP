from django.contrib import messages
from django.db.models import Avg, Q
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.formats import number_format
from django.views.generic import DetailView, ListView, TemplateView, UpdateView

from audit.models import SecurityLog
from core.fields import collapse_spaces
from core.mixins import GroupRequiredMixin
from core.models import CustomUser

from .models import BackupRecord, RolePermissionScope, ServerStatus

BackupStatus = BackupRecord.Status

BACKUP_LEVELS = {
    BackupStatus.CONCLUIDO: "success",
    BackupStatus.AGENDADO: "neutral",
    BackupStatus.FALHOU: "danger",
}

BACKUP_TITLES = {
    BackupStatus.CONCLUIDO: "Backup automático concluído",
    BackupStatus.AGENDADO: "Backup agendado",
    BackupStatus.FALHOU: "Falha no backup",
}

UNKNOWN_BACKUP_TITLE = "Backup com situação desconhecida"


def backup_badge(backup):
    return {
        "label": backup.get_status_display(),
        "level": BACKUP_LEVELS.get(backup.status, "neutral"),
    }


def backup_title(backup):
    return BACKUP_TITLES.get(backup.status, UNKNOWN_BACKUP_TITLE)


class HomeSuperadminView(GroupRequiredMixin, TemplateView):
    required_group = "Superadmin"
    template_name = "superadmin/home_superadmin.html"

    ACTIVITIES_SHOWN = 5

    @staticmethod
    def momento(quando):
        return f"{timezone.localtime(quando):%d/%m %H:%M}" if quando else "sem data"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)

        today_start = timezone.localtime(timezone.now()).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        alert_servers = list(ServerStatus.objects.with_alert())
        uptime_medio = ServerStatus.objects.aggregate(media=Avg("uptime_percent"))[
            "media"
        ]

        context["indicators"] = [
            {
                "label": "Uptime",
                "value": f"{number_format(round(uptime_medio, 1), 1)}%"
                if uptime_medio is not None
                else "—",
            },
            {
                "label": "Usuários ativos",
                "value": CustomUser.objects.filter(is_active=True).count(),
            },
            {
                "label": "Logs hoje",
                "value": SecurityLog.objects.filter(
                    created_at__gte=today_start
                ).count(),
            },
            {"label": "Alertas abertos", "value": len(alert_servers)},
        ]

        alert_server = alert_servers[0] if alert_servers else None
        context["alert_server"] = alert_server
        context["alert_message"] = (
            alert_server.alert_message()
            if alert_server
            else "Nenhum alerta ativo no momento."
        )

        context["activities"] = self.recent_activities()

        return context

    def recent_activities(self):
        items = []

        for backup in BackupRecord.objects.latest_first()[: self.ACTIVITIES_SHOWN]:
            items.append(
                {
                    "kind": "backup",
                    "title": backup_title(backup),
                    **backup_badge(backup),
                    "detail": f"{self.momento(backup.event_at)} — {backup.escopo}",
                    "url": reverse("superadmin:backups"),
                    "link_label": "Ver backups",
                    "when": backup.event_at,
                }
            )

        for log in SecurityLog.objects.order_by("-created_at", "-pk")[
            : self.ACTIVITIES_SHOWN
        ]:
            items.append(
                {
                    "kind": "security",
                    "title": log.get_action_display(),
                    "detail": f"{self.momento(log.created_at)} — "
                    f"{log.detail or log.user_identifier or 'sem detalhe'}",
                    "url": reverse("superadmin:log_detail", args=[log.pk]),
                    "link_label": "Ver log de segurança",
                    "when": log.created_at,
                }
            )

        dated = [item for item in items if item["when"] is not None]
        undated = [item for item in items if item["when"] is None]
        dated.sort(key=lambda item: item["when"], reverse=True)
        return (dated + undated)[: self.ACTIVITIES_SHOWN]


class PerfilSuperadminView(GroupRequiredMixin, UpdateView):
    required_group = "Superadmin"
    model = CustomUser
    template_name = "superadmin/perfil.html"
    success_url = reverse_lazy("superadmin:perfil")
    fields = (
        "first_name",
        "last_name",
        "email",
        "data_nascimento",
    ) + CustomUser.ADDRESS_FIELDS

    def get_object(self, queryset=None):
        return self.request.user

    def form_valid(self, form):
        messages.success(self.request, "Perfil atualizado com sucesso!")
        return super().form_valid(form)


class ServerStatusView(GroupRequiredMixin, ListView):
    required_group = "Superadmin"
    model = ServerStatus
    template_name = "superadmin/server_status.html"
    context_object_name = "servidores"


class SecurityLogView(GroupRequiredMixin, ListView):
    required_group = "Superadmin"
    model = SecurityLog
    template_name = "superadmin/security_logs.html"
    context_object_name = "logs"
    paginate_by = 20

    SEVERIDADE_POR_ACTION = {
        SecurityLog.Action.LOGIN_FAILED: "critico",
        SecurityLog.Action.ACCESS_DENIED: "critico",
        SecurityLog.Action.ROLE_CHANGE: "atencao",
        SecurityLog.Action.PERMISSION_CHANGE: "atencao",
        SecurityLog.Action.DELETE: "atencao",
    }

    def search_term(self):
        return collapse_spaces(self.request.GET.get("q", ""))

    def get_queryset(self):
        queryset = super().get_queryset()
        termo = self.search_term()
        if termo:
            condicao = Q(detail__icontains=termo) | Q(user_identifier__icontains=termo)
            acoes = SecurityLog.Action.codes_matching(termo)
            if acoes:
                condicao |= Q(action__in=acoes)
            queryset = queryset.filter(condicao)
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        for log in context["logs"]:
            log.severidade = self.SEVERIDADE_POR_ACTION.get(log.action, "info")
        context["search"] = self.search_term()
        return context


class SecurityLogDetailView(GroupRequiredMixin, DetailView):
    required_group = "Superadmin"
    model = SecurityLog
    template_name = "superadmin/security_log_detail.html"
    context_object_name = "log"


class RolePermissionScopeView(GroupRequiredMixin, ListView):
    required_group = "Superadmin"
    model = RolePermissionScope
    template_name = "superadmin/role_permissions.html"
    context_object_name = "escopos"


class RolePermissionScopeUpdateView(GroupRequiredMixin, UpdateView):
    required_group = "Superadmin"
    model = RolePermissionScope
    fields = ["escopo_acesso"]
    template_name = "superadmin/role_permission_form.html"
    success_url = reverse_lazy("superadmin:permissoes")


class BackupListView(GroupRequiredMixin, ListView):
    required_group = "Superadmin"
    model = BackupRecord
    template_name = "superadmin/backups.html"
    context_object_name = "backups"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["rows"] = [
            {"backup": backup, **backup_badge(backup)} for backup in context["backups"]
        ]
        return context
