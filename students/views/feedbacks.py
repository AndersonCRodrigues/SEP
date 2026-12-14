from datetime import timedelta

from django.db import DatabaseError
from django.utils import timezone
from django.views.generic import TemplateView

from patient.models import ProgressNote
from triage.models import TriageFeedback
from utils.masking import student_patient_label

from ..models import FeedbackRead
from .access import StudentOnly
from .dates import received_label

COLUMNS = ("Referente a:", "Realizada por:", "Recebida:", "Status:")
NO_AUTHOR = "Autor não identificado"
EDIT_MARGIN = timedelta(minutes=1)


def feedback_status(created_at, updated_at, read_at=None):
    latest_change = max(created_at, updated_at)
    if read_at is not None:
        if read_at >= latest_change:
            return "Lida", "success"
        return "Editada", "danger"
    if updated_at - created_at > EDIT_MARGIN:
        return "Editada", "danger"
    return "Novo", "warning"


def author_name(user):
    return user.get_full_name() if user else NO_AUTHOR


class StudentFeedbacksView(StudentOnly, TemplateView):
    template_name = "student/feedbacks.html"

    UNAVAILABLE = "Não foi possível carregar os feedbacks agora."

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["columns"] = COLUMNS

        try:
            context["feedbacks"] = self.feedbacks(
                self.request.user, timezone.localtime()
            )
        except DatabaseError:
            context["feedbacks_error"] = self.UNAVAILABLE

        return context

    @classmethod
    def feedbacks(cls, user, now):
        received = cls.triage_feedbacks(user) + cls.record_feedbacks(user)
        received.sort(key=lambda item: item["moment"], reverse=True)

        for item in received:
            label, level = feedback_status(
                item["moment"], item["changed"], item["read_at"]
            )
            item["received"] = received_label(item["moment"], now)
            item["label"] = label
            item["level"] = level

        return received

    @staticmethod
    def triage_feedbacks(user):
        items = list(
            TriageFeedback.objects.visible_to(user).select_related(
                "author", "triage__patient"
            )
        )
        reads = FeedbackRead.triage_reads_for(user, [item.pk for item in items])
        return [
            {
                "subject": (
                    f"Triagem - {student_patient_label(feedback.triage.patient)}"
                ),
                "author": author_name(feedback.author),
                "moment": feedback.created_at,
                "changed": feedback.updated_at,
                "read_at": reads.get(feedback.pk),
            }
            for feedback in items
        ]

    @staticmethod
    def record_feedbacks(user):
        notes = list(
            ProgressNote.objects.visible_to(user)
            .filter(confirmed_at__isnull=False)
            .select_related("confirmed_by", "patient")
        )
        reads = FeedbackRead.note_reads_for(user, [note.pk for note in notes])
        return [
            {
                "subject": f"Prontuário - {student_patient_label(note.patient)}",
                "author": author_name(note.confirmed_by),
                "moment": note.confirmed_at,
                "changed": note.updated_at,
                "read_at": reads.get(note.pk),
            }
            for note in notes
        ]
