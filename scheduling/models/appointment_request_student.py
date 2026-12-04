from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.models import CustomUser
from core.permissions import ALL, BusinessRulesMixin, RoleScopedQuerySet
from students.models import Student
from utils.fields import EncryptedTextField
from .room import RoomBooking,Room
Role = CustomUser.Role


class AppointmentRequestStudentQuerySet(RoleScopedQuerySet):
    VISIBLE_TO = {
        Role.SUPERVISOR: ALL,
        Role.ADMINISTRATIVO: ALL,
        Role.ALUNO: lambda u: Q(student_id=u.pk),
    }


class AppointmentRequestStudent(BusinessRulesMixin, models.Model):

    class Status(models.TextChoices):
        PENDING = "PE", "Pendente"
        ACCEPTED = "AC", "Aceita"
        DECLINED = "DE", "Recusada"

    student = models.ForeignKey(
        Student,
        on_delete=models.PROTECT,
        related_name="appointment_requests_student",
        verbose_name="Aluno",
    )

    chosen_day=models.IntegerField(
        choices= RoomBooking.Weekday.choices,
        verbose_name="Escolha apenas um dia "
        
    )
    
    student_room=models.ForeignKey(
        Room,
        on_delete=models.PROTECT,
        related_name="student_room_request",
        verbose_name="Salas disponíveis"
    )
    chosen_time=models.TimeField(
        verbose_name="Hórarios disponíveis"
    )

    notes = EncryptedTextField(blank=True, verbose_name="Observações")

    status = models.CharField(
        max_length=2,
        choices=Status.choices,
        default=Status.PENDING,
        verbose_name="Situação",
    )

    response = models.TextField(blank=True, verbose_name="Resposta")

    answered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="answered_appointment_requests_student",
        verbose_name="Respondida por",
    )

    answered_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name="Respondida em",
    )
    def __str__(self):
        return f"{self.student} selecionou a sala {self.student_room} para o dia {self.chosen_day}"

    created_at = models.DateTimeField(auto_now_add=True, verbose_name="Solicitada em")

    objects = AppointmentRequestStudentQuerySet.as_manager()

    CREATABLE_BY = (Role.ALUNO,)
    EDITABLE_FIELDS = {
        Role.ADMINISTRATIVO: ("status", "response", "answered_by", "answered_at"),
    }
    DELETABLE_BY = ()

    class Meta:
        verbose_name = "Solicitação de horário"
        verbose_name_plural = "Solicitações de horário"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["student"],
                condition=Q(status="PE"),
                name="one_pending_request_per_student",
                violation_error_message=(
                    "Você já tem uma solicitação de horário pendente."
                ),
            ),
            models.CheckConstraint(
                condition=(
                    Q(status="PE", answered_at__isnull=True)
                    | (~Q(status="PE") & Q(answered_at__isnull=False))
                ),
                name="request_student_answered_only_when_not_pending",
            ),
            models.UniqueConstraint(
                fields=["student_room","chosen_day","chosen_time"],
                condition=Q(status="PE"),
                name="one_pending_request_per_room",
                violation_error_message=(
                    "Esta vaga já foi solicitada por outro aluno"
                )
            )
        ]

    @property
    def is_pending(self):
        return self.status == self.Status.PENDING

    def clean(self):
        super().clean()

    def answer(self, user, accepted, response=""):
        if "status" not in self.editable_fields_for(user):
            raise ValidationError(
                "Só o Administrativo responde solicitações de horário."
            )

        status = self.Status.ACCEPTED if accepted else self.Status.DECLINED
        response_text = response.strip()
        answered_by = user
        answered_at = timezone.now()

        new_status = AppointmentRequestStudent.objects.filter(
            pk=self.pk, status=self.Status.PENDING
        ).update(
            status=status,
            response=response_text,
            answered_by=answered_by,
            answered_at=answered_at,
        )

        if new_status == 0:
            raise ValidationError("Esta solicitação já foi respondida.")
        self.status = status
        self.response = response_text
        self.answered_by = answered_by
        self.answered_at = answered_at

    
