from django.conf import settings
from django.db import models
from django.db.models import CheckConstraint, Q, UniqueConstraint
from django.utils import timezone


class FeedbackRead(models.Model):
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="feedback_reads",
        verbose_name="Destinatário",
    )

    triage_feedback = models.ForeignKey(
        "triage.TriageFeedback",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="read_receipts",
        verbose_name="Feedback de triagem",
    )

    progress_note = models.ForeignKey(
        "patient.ProgressNote",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="read_receipts",
        verbose_name="Evolução de prontuário",
    )

    read_at = models.DateTimeField(default=timezone.now, verbose_name="Lido em")

    class Meta:
        verbose_name = "Leitura de feedback"
        verbose_name_plural = "Leituras de feedbacks"
        constraints = [
            CheckConstraint(
                condition=(
                    (Q(triage_feedback__isnull=False) & Q(progress_note__isnull=True))
                    | (Q(triage_feedback__isnull=True) & Q(progress_note__isnull=False))
                ),
                name="feedback_read_exactly_one_target",
            ),
            UniqueConstraint(
                fields=["recipient", "triage_feedback"],
                condition=Q(triage_feedback__isnull=False),
                name="one_read_per_recipient_and_triage_feedback",
            ),
            UniqueConstraint(
                fields=["recipient", "progress_note"],
                condition=Q(progress_note__isnull=False),
                name="one_read_per_recipient_and_progress_note",
            ),
        ]

    @classmethod
    def mark_triage_feedback(cls, user, feedback, read_at=None):
        moment = read_at or timezone.now()
        receipt, _ = cls.objects.update_or_create(
            recipient=user,
            triage_feedback=feedback,
            defaults={"read_at": moment},
        )
        return receipt

    @classmethod
    def mark_progress_note(cls, user, note, read_at=None):
        moment = read_at or timezone.now()
        receipt, _ = cls.objects.update_or_create(
            recipient=user,
            progress_note=note,
            defaults={"read_at": moment},
        )
        return receipt

    @classmethod
    def triage_reads_for(cls, user, feedback_ids):
        if not feedback_ids:
            return {}
        return dict(
            cls.objects.filter(
                recipient_id=user.pk,
                triage_feedback_id__in=feedback_ids,
            ).values_list("triage_feedback_id", "read_at")
        )

    @classmethod
    def note_reads_for(cls, user, note_ids):
        if not note_ids:
            return {}
        return dict(
            cls.objects.filter(
                recipient_id=user.pk,
                progress_note_id__in=note_ids,
            ).values_list("progress_note_id", "read_at")
        )

    def __str__(self):
        target = self.triage_feedback or self.progress_note
        return f"Leitura de {self.recipient} em {target}"
