from scheduling.models import AppointmentRequestStudent,Appointment
from .access import AdministrativeOnly
from django.views.generic.list import ListView
from django.views import View
from django.shortcuts import get_object_or_404, redirect
from django.core.exceptions import ValidationError
from django.contrib import messages



class RequestsView(AdministrativeOnly, ListView):
    template_name = "administration/requests.html"
    model = AppointmentRequestStudent
    context_object_name = "pedidos"

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.filter(status=AppointmentRequestStudent.Status.PENDING)


class AnswerRequestView(AdministrativeOnly, View):
    def post(self, request, pk):
        order = get_object_or_404(AppointmentRequestStudent, pk=pk)
        decision = request.POST.get("decisao")
        response = request.POST.get("response", "")
        if decision not in ("aceitar", "recusar"):
            raise ValidationError("Escolha uma opção válida.")
        else:
            try:
                order.answer(request.user, decision == "aceitar", response)
                messages.success(request, "Resposta registrada.")
            except ValidationError as error:
                messages.error(request, error.messages[0])
        return redirect("administration:solicitacoes")
    
    
class RegisterHours(AdministrativeOnly,View):
    def post(self,request,pk):
        order=get_object_or_404(Appointment,pk=pk)        
        status=request.POST.get("horas_situacao")
        try:
            order.register_hours(request.user,status)
            messages.success(request, "Horas registrada.")
        except ValidationError as error:
                        messages.error(request, error.messages[0])
        return redirect("administration:agenda")
        
        
