from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import DatabaseError, transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.views.generic import TemplateView, UpdateView

from core.mixins import GroupRequiredMixin
from core.utils import (
    generate_temporary_password,
    send_temporary_password_email,
    sincronizar_grupo,
)

from ..forms import AlunoCreationForm
from ..models import Student
from .access import StudentOnly

RETRY_MESSAGE = (
    "Não foi possível concluir o cadastro. Nenhum dado foi salvo, tente novamente."
)
INITIAL_CREDENTIALS_SESSION_KEY = "student_initial_credentials"


class PainelEstudanteView(StudentOnly, TemplateView):
    template_name = "student/student_panel.html"


class PerfilAlunoView(GroupRequiredMixin, UpdateView):
    required_group = "Students"
    model = Student
    fields = [
        "first_name",
        "last_name",
        "telefone",
        "logradouro",
        "number",
        "complement",
        "bairro",
        "municipality",
        "city",
        "state",
        "cep",
    ]
    template_name = "student/perfil.html"
    success_url = reverse_lazy("students:home")

    def get_object(self, queryset=None):
        return get_object_or_404(Student, pk=self.request.user.pk)


class MeuProfessorView(StudentOnly, TemplateView):
    template_name = "student/meu_professor.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        aluno = get_object_or_404(Student, pk=self.request.user.pk)
        context["professor"] = aluno.current_advisor
        return context


@login_required
def cadastrar_aluno(request):
    if not request.user.has_perm("students.add_student"):
        raise PermissionDenied("Apenas Coordenadores podem cadastrar Alunos.")

    if request.method == "POST":
        form = AlunoCreationForm(request.POST)
        if form.is_valid():
            senha_inicial = generate_temporary_password()
            try:
                with transaction.atomic():
                    user = form.save(commit=False)
                    user.set_password(senha_inicial)
                    user.must_change_password = True
                    user.save()
                    sincronizar_grupo(user)
            except DatabaseError:
                form.add_error(None, RETRY_MESSAGE)
            else:
                pendentes = request.session.get(INITIAL_CREDENTIALS_SESSION_KEY, [])
                if isinstance(pendentes, dict):
                    pendentes = [pendentes]
                request.session[INITIAL_CREDENTIALS_SESSION_KEY] = [
                    *pendentes,
                    {
                        "name": user.get_full_name(),
                        "email": user.email,
                        "matricula": user.matricula,
                        "senha_inicial": senha_inicial,
                    },
                ]
                request.session.save()
                send_temporary_password_email(
                    user,
                    senha_inicial,
                    usuario_responsavel=request.user,
                )
                messages.success(request, "Aluno cadastrado com sucesso!")
                return redirect("supervisor:painel")
    else:
        form = AlunoCreationForm()

    return render(request, "student/cadastro.html", {"form": form})
