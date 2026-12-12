from .access import StudentOnly
from django.views.generic import TemplateView
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.contrib import messages
from datetime import date
from ..models import StudentActivity









class MyHours(StudentOnly,TemplateView):
    template_name=("student/hours.html")
    TOTAL_HOURS=200
    def get_context_data(self, **kwargs):
            context = super().get_context_data(**kwargs)
            student=self.request.user
            date_hours=timezone.localdate()
            if date_hours.month<=6:
                start_internship=date(date_hours.year,2,20)
                end_internship=date(date_hours.year,6,30)
            else:
                start_internship=date(date_hours.year,8,20)
                end_internship=date(date_hours.year,12,30)
            
            total_hours_internship=StudentActivity.total_hours_for(student,start_internship,end_internship)
            context["total_hours_internship"]=total_hours_internship
            context["total_hour"]=self.TOTAL_HOURS
            context["remaining"]=max(self.TOTAL_HOURS-total_hours_internship,0)
            context["hours_percent"]=min(total_hours_internship/self.TOTAL_HOURS*100,100)
            context["ativity_recent"]=StudentActivity.objects.filter(student=student).order_by("-date")[:5]
            
            return context

    