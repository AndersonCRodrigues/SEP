from django import forms
from django.contrib.auth.forms import UserCreationForm
from core.models import CustomUser

from .models import TERM_VALIDATOR, Student


from scheduling.models import AppointmentRequestStudent, RoomBooking, Room
from datetime import time


class AlunoCreationForm(UserCreationForm):
    # A senha inicial individual e gerada automaticamente na view e
    # obrigatoriamente trocada pelo aluno no primeiro acesso.
    password1 = None
    password2 = None

    periodo = forms.CharField(
        label="Período (AAAA.1 ou AAAA.2)",
        max_length=6,
        required=False,
        validators=[TERM_VALIDATOR],
        widget=forms.TextInput(attrs={"placeholder": "2026.1"}),
    )

    field_order = [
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
        "matricula",
        "periodo",
        "current_advisor",
    ]

    class Meta:
        model = Student
        fields = (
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
            "matricula",
            "current_advisor",
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.role = CustomUser.Role.ALUNO
        self.fields["current_advisor"].label = "Professor responsável"
        self.fields["current_advisor"].required = False

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("periodo") and not cleaned_data.get("current_advisor"):
            self.add_error(
                "periodo",
                "Escolha o professor responsável para registrar o período.",
            )
        return cleaned_data

    def save(self, commit=True):
        aluno = forms.ModelForm.save(self, commit=False)
        aluno.role = CustomUser.Role.ALUNO
        aluno.must_change_password = True
        # O periodo e do vinculo com o professor: quem grava e o signal de
        # Student, que le _advising_term ao abrir a orientacao.
        periodo = self.cleaned_data.get("periodo")
        if periodo:
            aluno._advising_term = periodo
        if commit:
            aluno.save()
        return aluno

    def clean_matricula(self):
        matricula = self.cleaned_data.get("matricula")
        if not matricula:
            raise forms.ValidationError("Matrícula é obrigatória.")
        return matricula


class AppointmentRequestForm(forms.ModelForm):
    NOTES_LIMIT = 500
    hour_rooms = {
        RoomBooking.Weekday.FRIDAY: [
            time(8),
            time(10),
            time(12),
            time(14),
            time(16),
            time(18),
        ],
        RoomBooking.Weekday.MONDAY: [time(9), time(11), time(13), time(15), time(17)],
        RoomBooking.Weekday.SATURDAY: [
            time(7),
            time(9),
            time(10),
            time(12),
            time(13),
            time(14),
        ],
        RoomBooking.Weekday.THURSDAY: [
            time(6),
            time(10),
            time(15),
            time(16),
            time(17),
            time(17),
        ],
        RoomBooking.Weekday.TUESDAY: [
            time(8),
            time(9),
            time(10),
            time(11),
            time(12),
            time(13),
        ],
        RoomBooking.Weekday.WEDNESDAY: [
            time(8),
            time(10),
            time(12),
            time(14),
            time(16),
            time(17),
        ],
    }

    notes = forms.CharField(
        label="Observações (opcional)",
        required=False,
        max_length=NOTES_LIMIT,
        widget=forms.Textarea(attrs={"rows": 4, "maxlength": NOTES_LIMIT}),
        error_messages={
            "max_length": "Use no máximo %(limit_value)d caracteres.",
        },
    )

    class Meta:
        model = AppointmentRequestStudent
        fields = ("chosen_day", "chosen_time", "notes", "student_room")
        widgets = {
            "chosen_day": forms.RadioSelect,
        }
        error_messages = {
            "chosen_day": {
                "required": "Escolha um dia das opções abaixo.",
                "invalid_choice": "Escolha um período da lista.",
            },
        }

    def __init__(self, *args, **kwargs):
        day = kwargs.pop("day", None)
        super().__init__(*args, **kwargs)
        if day and day.isdigit():
            num_day = int(day)
            day_list = self.hour_rooms.get(num_day, [])
            choices = [
                (hour.strftime("%H:%M"), hour.strftime("%H:%M")) for hour in day_list
            ]
            self.fields["chosen_time"].widget = forms.Select(choices=choices)
            self.fields["chosen_day"].initial = num_day
        self.fields["student_room"].queryset = Room.objects.usable()

    def save_for(self, student):
        self.instance.student = student
        return self.save()
