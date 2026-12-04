from django.contrib import messages
from django.db import DatabaseError, IntegrityError, transaction
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import FormView
from datetime import time

from scheduling.models import AppointmentRequestStudent

from ..forms import AppointmentRequestForm
from ..models import Student
from .access import StudentOnly



RequestStatus = AppointmentRequestStudent.Status




class AppointmentRequestView(StudentOnly, FormView):
    template_name = "student/request_room.html"
    form_class = AppointmentRequestForm
    success_url = reverse_lazy("students:agendamentos")

    PENDING = "Você já tem uma solicitação de horário pendente."
    SENT = "Solicitação enviada. Aguarde a resposta do Administrativo."
    UNAVAILABLE = "Não foi possível registrar sua solicitação agora."
    NOT_FOUND = "Seu cadastro de paciente não foi encontrado."

    def test_func(self):
        return super().test_func() and AppointmentRequestStudent.can_be_created_by(
            self.request.user
        )

    def pending_request(self):
        return (
            AppointmentRequestStudent.objects.visible_to(self.request.user)
            .filter(status=RequestStatus.PENDING)
            .first()
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        try:
            context["pending_request"] = self.pending_request()
        except DatabaseError:
            context["request_error"] = self.UNAVAILABLE
        return context

    def post(self, request, *args, **kwargs):
        try:
            pending = self.pending_request()
        except DatabaseError:
            messages.error(request, self.UNAVAILABLE)
            return redirect(self.success_url)

        if pending:
            messages.error(request, self.PENDING)
            return redirect(self.success_url)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        student = Student.objects.filter(pk=self.request.user.pk).first()
        if student is None:
            form.add_error(None, self.NOT_FOUND)
            return self.form_invalid(form)

        try:
            with transaction.atomic():
                form.save_for(student)
        except IntegrityError:
            messages.error(self.request, self.PENDING)
            return redirect(self.success_url)
        except DatabaseError:
            form.add_error(None, self.UNAVAILABLE)
            return self.form_invalid(form)

        messages.success(self.request, self.SENT)
        return super().form_valid(form)
    
    def get_form_kwargs(self):
        kwargs= super().get_form_kwargs()
        kwargs["day"]=self.request.GET.get("day")
        return kwargs
   