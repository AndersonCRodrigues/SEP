from .access import StudentOnly
from django.views.generic import TemplateView
from django.utils import timezone
from datetime import date
from ..models import Student, StudentActivity


class MyHours(StudentOnly, TemplateView):
    template_name = "student/hours.html"
    TOTAL_HOURS = 200

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        student = Student.objects.get(pk=self.request.user.pk)
        date_hours = timezone.localdate()
        if date_hours.month <= 6:
            start_internship = date(date_hours.year, 2, 20)
            end_internship = date(date_hours.year, 6, 30)
        else:
            start_internship = date(date_hours.year, 8, 20)
            end_internship = date(date_hours.year, 12, 30)

        end_internship = min(end_internship, date_hours)
        total_hours_internship = StudentActivity.total_hours_for(
            student, start_internship, end_internship
        )
        context["total_hours_internship"] = total_hours_internship
        context["total_hour"] = self.TOTAL_HOURS
        context["remaining"] = max(self.TOTAL_HOURS - total_hours_internship, 0)
        context["hours_percent"] = min(
            total_hours_internship / self.TOTAL_HOURS * 100, 100
        )
        context["ativity_recent"] = StudentActivity.objects.filter(
            student=student, date__lte=date_hours
        ).order_by("-date")[:5]

        return context
