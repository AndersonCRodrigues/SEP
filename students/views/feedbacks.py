from datetime import timedelta

from django.db import DatabaseError
from django.utils import timezone
from django.views.generic import TemplateView

from .access import StudentOnly
from .dates import received_label
from .feedback_sources import (
    all_feedbacks,
    record_feedbacks,
    triage_feedbacks,
)

COLUMNS = ("Referente a:", "Realizada por:", "Recebida:", "Status:")
EDIT_MARGIN = timedelta(minutes=1)


def feedback_status(moment, updated_at, read_at=None):
    latest_change = max(moment, updated_at)
    if read_at is not None:
        if read_at >= latest_change:
            return "Lida", "success"
        return "Editada", "danger"
    if updated_at - moment > EDIT_MARGIN:
        return "Editada", "danger"
    return "Novo", "warning"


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
        received = all_feedbacks(user)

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
        return triage_feedbacks(user)

    @staticmethod
    def record_feedbacks(user):
        return record_feedbacks(user)
