from django.db import transaction
from django.db.models import Count
from django.db.models.signals import post_save, pre_save, post_delete
from django.dispatch import receiver
from django.utils import timezone
from django.apps import apps
from core.models import CustomUser

from .models import Advising, CaseAssignment, Student, StudentActivity, current_term

ACTIVITY_TYPE_BY_APPOINTMENT_KIND = {
    "TR": StudentActivity.ActivityType.SCREENING,
    "SE": StudentActivity.ActivityType.SESSION,
}

LINKED_FIELDS = ("current_advisor_id",)


@receiver([post_save, post_delete], sender="scheduling.Appointment")
def sync_student_activity(sender, instance, signal, **kwargs):
    day = timezone.localtime(instance.scheduled_at).date()
    student_id = instance.assigned_student_id
    responsible_id = instance.teacher_id or getattr(
        instance.assigned_student, "current_advisor_id", None
    )

    with transaction.atomic():
        own_rows = StudentActivity.objects.filter(appointment_id=instance.pk)
        previous_days = set(own_rows.values_list("student_id", "date"))
        execution = own_rows.filter(category=StudentActivity.Category.EXECUTION)

        attended = (
            signal is post_save
            and instance.status == sender.Status.ATTENDED
            and student_id
            and responsible_id
        )
        if attended:
            current = execution.first()
            defaults = {
                "student_id": student_id,
                "date": day,
                "activity_type": ACTIVITY_TYPE_BY_APPOINTMENT_KIND[instance.kind],
                "responsible_supervisor_id": responsible_id,
                "hours_worked": StudentActivity.HOURS_WORKED,
            }
            if (
                current is not None
                and current.hours_worked != StudentActivity.HOURS_WORKED
                and current.original_hours is None
            ):
                defaults["original_hours"] = current.hours_worked
            StudentActivity.objects.update_or_create(
                appointment=instance,
                category=StudentActivity.Category.EXECUTION,
                defaults=defaults,
            )
        else:
            execution.delete()

        # dias antigos primeiro (remarcação ou troca de aluno)
        for old_student_id, old_day in previous_days - {(student_id, day)}:
            sync_daily_participation(old_student_id, old_day)
        if student_id:
            sync_daily_participation(student_id, day)

@transaction.atomic
def sync_daily_participation(student_id, day):
    student = Student.objects.select_for_update().filter(pk=student_id).first()
    if student is None:
        return

    Appointment = apps.get_model("scheduling", "Appointment")
    appointments = Appointment.objects.filter(
        assigned_student_id=student_id,
        scheduled_at__date=day,
        status__in=(
            Appointment.Status.ATTENDED,
            Appointment.Status.PATIENT_NO_SHOW,
        ),
    ).order_by("scheduled_at", "pk")
    if student.current_advisor_id is None:
        appointments = appointments.filter(teacher__isnull=False)
    by_id = {appointment.pk: appointment for appointment in appointments}

    rows = list(
        StudentActivity.objects.select_for_update()
        .filter(
            student_id=student_id,
            date=day,
            category=StudentActivity.Category.PARTICIPATION,
            appointment__isnull=False,  # não mexe em lançamento manual
        )
        .order_by("pk")
    )

    keep = None
    if by_id:
        keep = next(
            (row for row in rows if row.appointment_id in by_id),
            rows[0] if rows else None,
        )
    for row in rows:
        if keep is None or row.pk != keep.pk:
            row.delete()
    if not by_id:
        return

    source = (keep and by_id.get(keep.appointment_id)) or next(iter(by_id.values()))
    values = {
        "appointment": source,
        "student_id": student_id,
        "date": day,
        "activity_type": ACTIVITY_TYPE_BY_APPOINTMENT_KIND[source.kind],
        "responsible_supervisor_id": source.teacher_id or student.current_advisor_id,
        "hours_worked": StudentActivity.PARTICIPATION_HOURS,
    }

    if keep is None:
        StudentActivity.objects.create(
            category=StudentActivity.Category.PARTICIPATION, **values
        )
        return

    if (
        keep.hours_worked != StudentActivity.PARTICIPATION_HOURS
        and keep.original_hours is None
    ):
        values["original_hours"] = keep.hours_worked
    for field, value in values.items():
        setattr(keep, field, value)
    keep.save()

@receiver(pre_save, sender=Student)
def capture_previous_links(sender, instance, **kwargs):
    stored = (
        Student.objects.filter(pk=instance.pk).values(*LINKED_FIELDS).first()
        if instance.pk
        else None
    )
    instance._previous_links = stored or dict.fromkeys(LINKED_FIELDS)


@receiver(post_save, sender=Student)
def sync_link_history(sender, instance, **kwargs):
    previous = getattr(instance, "_previous_links", None)
    if previous is None:
        return

    del instance._previous_links
    term = instance.__dict__.pop("_advising_term", None)

    if previous["current_advisor_id"] != instance.current_advisor_id:
        with transaction.atomic():
            Advising.objects.sync_from_student(instance, term=term)


@receiver(post_save, sender=CaseAssignment)
def vincular_professor_por_area(sender, instance, created, **kwargs):
    """Regra pedida por produto (checkpoint de 16/09): quando um aluno
    recebe uma área de atuação, ele vira instantaneamente orientando de um
    professor que atue nessa mesma área.

    CaseAssignment é o único lugar do sistema onde um aluno "recebe" uma
    área hoje -- Student não tem campo de área próprio, só a property
    `acting_area`, derivada do caso aberto (ver students/models/student.py).
    Por isso o gatilho é aqui, e não em Student.

    Duas suposições assumidas, para confirmar com produto se estiverem
    erradas:
    1. Só age se o aluno AINDA NÃO tem orientador -- não troca quem já foi
       vinculado a outro professor. Se a regra é sempre sobrescrever,
       remover o "if aluno.current_advisor_id is not None: return" abaixo.
    2. Se mais de um professor atua na mesma área, escolhe o que tem menos
       orientandos no momento (balanceamento simples). Se a regra é outra
       (ex.: sempre o mais antigo, sempre aleatório), trocar o
       .annotate/.order_by abaixo.
    """
    if not created or instance.end_date is not None:
        return

    aluno = instance.student
    if aluno.current_advisor_id is not None:
        return

    from teacher.models import Teacher

    professor = (
        Teacher.objects.filter(
            acting_areas=instance.acting_area,
            role__in=(CustomUser.Role.PROFESSOR, CustomUser.Role.SUPERVISOR),
        )
        .annotate(qtd_orientandos=Count("current_advisees"))
        .order_by("qtd_orientandos", "pk")
        .first()
    )
    if professor is None:
        return

    Advising.objects.change_advisor(aluno, professor, term=current_term())
