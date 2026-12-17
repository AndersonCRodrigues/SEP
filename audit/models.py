from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone

from core.fields import fold_text
from core.models import CustomUser
from core.permissions import ALL, BusinessRulesMixin, RoleScopedQuerySet

Role = CustomUser.Role


class SecurityLogQuerySet(RoleScopedQuerySet):
    VISIBLE_TO = {Role.SUPERADMIN: ALL}

    def expired(self):
        limit = timezone.now() - timedelta(days=SecurityLog.RETENTION_DAYS)
        return self.filter(created_at__lt=limit)


class SecurityLog(BusinessRulesMixin, models.Model):
    """Trilha de auditoria, retida por 1 ano.

    A limpeza depende do comando `purge_security_logs` rodar periodicamente.
    """

    RETENTION_DAYS = 365

    class Action(models.TextChoices):
        LOGIN = "LI", "Login"
        LOGOUT = "LO", "Logout"
        LOGIN_FAILED = "LF", "Falha de login"
        CREATE = "CR", "Criação"
        UPDATE = "UP", "Alteração"
        DELETE = "DE", "Exclusão"
        ACCESS_DENIED = "AD", "Acesso negado"
        ROLE_CHANGE = "RC", "Mudança de papel"
        PERMISSION_CHANGE = "PC", "Mudança de permissão"
        EXPORT = "EX", "Exportação"

        @classmethod
        def codes_matching(cls, term):
            needle = fold_text(term)
            return [action.value for action in cls if needle in fold_text(action.label)]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="security_logs",
        verbose_name="Usuário",
    )

    user_identifier = models.CharField(
        max_length=254,
        blank=True,
        verbose_name="Identificação do usuário",
    )

    action = models.CharField(
        max_length=2,
        choices=Action.choices,
        verbose_name="Ação",
    )

    target_model = models.CharField(
        max_length=100,
        blank=True,
        verbose_name="Model alvo",
    )

    target_id = models.CharField(max_length=50, blank=True, verbose_name="ID alvo")

    ip_address = models.GenericIPAddressField(
        null=True,
        blank=True,
        verbose_name="Endereço IP",
    )

    changes = models.JSONField(default=dict, blank=True, verbose_name="Alterações")

    detail = models.TextField(blank=True, verbose_name="Detalhe")

    created_at = models.DateTimeField(
        auto_now_add=True,
        db_index=True,
        verbose_name="Registrado em",
    )

    objects = SecurityLogQuerySet.as_manager()

    CREATABLE_BY = ()
    EDITABLE_FIELDS = {}
    DELETABLE_BY = ()

    class Meta:
        verbose_name = "Log de segurança"
        verbose_name_plural = "Logs de segurança"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["target_model", "target_id"]),
            models.Index(fields=["user", "created_at"]),
        ]

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Log de auditoria não pode ser alterado depois de criado.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Log de auditoria só sai pelo purge de retenção.")

    def __str__(self):
        who = self.user_identifier or "anônimo"
        return (
            f"{self.get_action_display()} por {who} em {self.created_at:%d/%m/%Y %H:%M}"
        )
