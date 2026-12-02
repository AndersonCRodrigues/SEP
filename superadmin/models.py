from django.db import models
from django.db.models import Case, F, Q, Value, When
from django.db.models.functions import Coalesce, Now
from core.models import CustomUser
from core.validators import PERCENT_RANGE, PERCENT_VALIDATORS
from django.core.exceptions import ValidationError


PERCENT_FIELDS = ("uptime_percent", "cpu_percent", "memoria_percent")


class ServerStatusQuerySet(models.QuerySet):
    def with_alert(self):
        Health = self.model.Health
        return self.filter(health__in=(Health.OFFLINE, Health.ATENCAO)).order_by(
            Case(When(health=Health.OFFLINE, then=Value(0)), default=Value(1)),
            "nome",
        )


class ServerStatus(models.Model):
    class Health(models.TextChoices):
        SAUDAVEL = "OK", "Saudável"
        ATENCAO = "AT", "Atenção"
        OFFLINE = "OF", "Indisponível"

    CPU_LIMIT_PERCENT = 80
    MEMORY_LIMIT_PERCENT = 85

    nome = models.CharField(max_length=100, verbose_name="Servidor")
    uptime_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        validators=PERCENT_VALIDATORS,
        verbose_name="Uptime (%)",
    )
    cpu_percent = models.PositiveSmallIntegerField(
        validators=PERCENT_VALIDATORS, verbose_name="CPU (%)"
    )
    memoria_percent = models.PositiveSmallIntegerField(
        validators=PERCENT_VALIDATORS, verbose_name="Memória (%)"
    )
    health = models.CharField(
        max_length=2, choices=Health.choices, default=Health.SAUDAVEL
    )
    atualizado_em = models.DateTimeField(auto_now=True)

    objects = ServerStatusQuerySet.as_manager()

    class Meta:
        verbose_name = "Status de servidor"
        verbose_name_plural = "Status de servidores"
        ordering = ["nome"]
        constraints = [
            models.CheckConstraint(
                condition=Q(**{f"{field}__range": PERCENT_RANGE}),
                name=f"serverstatus_{field}_range",
                violation_error_message="Percentual deve ficar entre 0 e 100.",
            )
            for field in PERCENT_FIELDS
        ]

    def __str__(self):
        return f"{self.nome} ({self.get_health_display()})"

    def metrics_over_limit(self):
        metrics = (
            ("CPU", self.cpu_percent, self.CPU_LIMIT_PERCENT),
            ("Memória", self.memoria_percent, self.MEMORY_LIMIT_PERCENT),
        )
        return [(name, value) for name, value, limit in metrics if value > limit]

    def alert_message(self):
        if self.health == self.Health.OFFLINE:
            return f"{self.nome} indisponível, sem resposta."
        exceeded = self.metrics_over_limit()
        if not exceeded:
            return f"{self.nome} em atenção."
        causes = " e ".join(f"{name} em {value}%" for name, value in exceeded)
        return f"{causes} no {self.nome}"


class RolePermissionScope(models.Model):
    role = models.CharField(
        max_length=2,
        choices=CustomUser.Role.choices,
        unique=True,
        verbose_name="Perfil",
    )
    escopo_acesso = models.CharField(max_length=255, verbose_name="Escopo de acesso")
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Escopo de permissão por perfil"
        verbose_name_plural = "Escopos de permissão por perfil"

    def __str__(self):
        return f"{self.get_role_display()} — {self.escopo_acesso}"


class BackupStatus(models.TextChoices):
    CONCLUIDO = "OK", "Concluído"
    AGENDADO = "AG", "Agendado"
    FALHOU = "ER", "Falhou"


BACKUP_DATE_RULES = {
    BackupStatus.CONCLUIDO: (
        ("executado_em",),
        "Backup concluído precisa da data de execução.",
    ),
    BackupStatus.AGENDADO: (
        ("agendado_para",),
        "Backup agendado precisa da data de agendamento.",
    ),
    BackupStatus.FALHOU: (
        ("executado_em", "agendado_para"),
        "Backup com falha precisa da data de execução ou de agendamento.",
    ),
}


def has_required_date(status, fields):
    rule = ~Q(status=status) | Q(date_unknown=True, created_at__isnull=True)
    for field in fields:
        rule |= Q(**{f"{field}__isnull": False})
    return rule


class BackupRecordQuerySet(models.QuerySet):
    def latest_first(self):
        return self.annotate(
            event_at=Case(
                When(status=BackupStatus.CONCLUIDO, then="executado_em"),
                When(status=BackupStatus.AGENDADO, then="agendado_para"),
                default=Coalesce("executado_em", "agendado_para"),
            )
        ).order_by(F("event_at").desc(nulls_last=True), "-pk")

    def by_activity(self):
        return (
            self.latest_first()
            .annotate(
                activity_at=Case(
                    When(status=BackupStatus.AGENDADO, then="created_at"),
                    When(
                        executado_em__isnull=True,
                        agendado_para__gt=Now(),
                        then="created_at",
                    ),
                    default="event_at",
                )
            )
            .order_by(F("activity_at").desc(nulls_last=True), "-pk")
        )


class BackupRecord(models.Model):
    Status = BackupStatus

    escopo = models.CharField(max_length=100, verbose_name="Escopo")
    tamanho = models.CharField(max_length=20, blank=True, verbose_name="Tamanho")
    status = models.CharField(
        max_length=2, choices=Status.choices, default=Status.AGENDADO
    )
    executado_em = models.DateTimeField(null=True, blank=True)
    agendado_para = models.DateTimeField(null=True, blank=True)
    date_unknown = models.BooleanField(
        default=False, editable=False, verbose_name="Data desconhecida"
    )
    created_at = models.DateTimeField(
        auto_now_add=True, null=True, verbose_name="Criado em"
    )

    objects = BackupRecordQuerySet.as_manager()

    class Meta:
        verbose_name = "Registro de backup"
        verbose_name_plural = "Registros de backup"
        ordering = ["-executado_em", "-agendado_para"]
        constraints = [
            models.CheckConstraint(
                condition=has_required_date(status, fields),
                name=f"backuprecord_{status.name.lower()}_has_date",
                violation_error_message=message,
            )
            for status, (fields, message) in BACKUP_DATE_RULES.items()
        ]

    def __str__(self):
        return f"{self.escopo} ({self.get_status_display()})"

    def failure_reason(self):
        if self.status != self.Status.FALHOU:
            return ""
        if self.executado_em:
            return "falha na execução"
        return "falha no agendamento" if self.agendado_para else ""

    def summary(self):
        reason = self.failure_reason()
        return f"{self.escopo} — {reason}" if reason else self.escopo

    def clean(self):
        super().clean()
        fields, message = BACKUP_DATE_RULES.get(self.status, ((), ""))
        is_legacy = self.date_unknown and not self._state.adding and not self.created_at
        if is_legacy or not fields:
            return
        if not any(getattr(self, field) for field in fields):
            raise ValidationError({fields[0]: message})
