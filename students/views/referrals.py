from django.db import DatabaseError
from django.views.generic import TemplateView

from utils.masking import student_patient_label

from ..models import CaseAssignment
from .access import StudentOnly

COLUMNS = ("Pacientes:", "Situação", "")


def referral_status(case):
    area = case.acting_area.nome
    if case.end_date is not None:
        return {
            "situation": f"Encerrado em {case.end_date:%d/%m/%Y} · {area}",
            "label": "Encerrado",
            "level": "secondary",
        }

    if case.assigned_by is not None:
        author = case.assigned_by.get_full_name() or case.assigned_by.email
        role = case.assigned_by.get_role_display()
        situation = f"Encaminhado por {author} ({role}) · {area}"
    else:
        situation = f"Em atendimento · {area} (desde {case.start_date:%d/%m/%Y})"

    return {
        "situation": situation,
        "label": "Ativo",
        "level": "success",
    }


class StudentReferralsView(StudentOnly, TemplateView):
    template_name = "student/encaminhamentos.html"

    UNAVAILABLE = "Não foi possível carregar os encaminhamentos agora."

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["columns"] = COLUMNS

        try:
            context["referrals"] = self.referrals(self.request.user)
        except DatabaseError:
            context["referrals_error"] = self.UNAVAILABLE

        return context

    @staticmethod
    def referrals(user):
        return [
            {
                "patient": student_patient_label(case.patient),
                **referral_status(case),
            }
            for case in CaseAssignment.objects.visible_to(user)
            .filter(end_date__isnull=True)
            .select_related("patient", "acting_area", "assigned_by")
            .order_by("-start_date", "patient__first_name")
        ]
