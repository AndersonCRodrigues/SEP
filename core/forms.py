from django import forms
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordChangeForm,
    UserCreationForm,
)

from areas.models import AreaActing
from patient.models import Patient
from students.models import Student
from teacher.models import Teacher

from .models import CustomUser

PERSONAL_FIELDS = (
    "email",
    "first_name",
    "last_name",
    "cpf",
    "telefone",
    "logradouro",
    "number",
    "complement",
    "bairro",
    "municipality",
    "city",
    "state",
    "cep",
    "role",
    "crp",
    "matricula",
)


class LoginEmailOuMatriculaForm(AuthenticationForm):
    username = forms.CharField(label="Email ou Matrícula (Paciente: CPF)")


class ForcePasswordChangeForm(PasswordChangeForm):
    def clean(self):
        cleaned_data = super().clean()
        new_password = cleaned_data.get("new_password2")
        if (
            new_password
            and not self.has_error("new_password2")
            and self.user.check_password(new_password)
        ):
            self.add_error(
                "new_password2",
                "A nova senha deve ser diferente da senha inicial.",
            )
        return cleaned_data


class CustomUserCreationForm(UserCreationForm):
    MODEL_BY_ROLE = {
        CustomUser.Role.PROFESSOR: Teacher,
        CustomUser.Role.SUPERVISOR: Teacher,
        CustomUser.Role.ALUNO: Student,
        CustomUser.Role.PACIENTE: Patient,
    }

    ROLES_REQUIRING_REGISTRATION = (
        CustomUser.Role.ALUNO,
        CustomUser.Role.PROFESSOR,
    )

    # O Supervisor tem area propria e supervisiona todas: o alcance vem das
    # permissoes, nao da ausencia de area.
    ROLES_REQUIRING_AREA = (
        CustomUser.Role.PROFESSOR,
        CustomUser.Role.SUPERVISOR,
    )

    acting_areas = forms.ModelMultipleChoiceField(
        queryset=AreaActing.objects.all(),
        required=False,
        label="Áreas de atuação",
        help_text="Obrigatório para Professor e Coordenador.",
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = CustomUser
        fields = PERSONAL_FIELDS + ("acting_areas",)

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get("role")

        if role in self.ROLES_REQUIRING_REGISTRATION and not cleaned_data.get(
            "matricula"
        ):
            self.add_error(
                "matricula", "Matrícula é obrigatória para Aluno e Professor."
            )

        if role in self.ROLES_REQUIRING_AREA and not cleaned_data.get("acting_areas"):
            self.add_error(
                "acting_areas",
                "Professor e Coordenador precisam de pelo menos uma área de atuação.",
            )

        return cleaned_data

    def _post_clean(self):
        model = self.MODEL_BY_ROLE.get(self.cleaned_data.get("role"))
        if model is not None:
            self.instance = model()

        super()._post_clean()

    def save(self, commit=True):
        user = super().save(commit=commit)
        if commit and isinstance(user, Teacher):
            user.acting_areas.set(self.cleaned_data["acting_areas"])
        return user


class SupervisorCreationForm(UserCreationForm):
    class Meta:
        model = CustomUser
        fields = PERSONAL_FIELDS

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].choices = [
            (value, label)
            for value, label in CustomUser.Role.choices
            if value == CustomUser.Role.SUPERVISOR
        ]
        self.initial["role"] = CustomUser.Role.SUPERVISOR

    def clean_role(self):
        role = self.cleaned_data["role"]
        if role != CustomUser.Role.SUPERVISOR:
            raise forms.ValidationError(
                "Pelo Superadmin, só é possível cadastrar Coordenador."
            )
        return role
