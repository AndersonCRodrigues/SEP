from patient.models import ProgressNote
from triage.models import TriageFeedback
from utils.masking import student_patient_label

NO_AUTHOR = "Autor não identificado"
KIND_TRIAGE = "triage"
KIND_RECORD = "record"


def _author_name(user):
    if not user:
        return NO_AUTHOR
    return user.get_full_name() or NO_AUTHOR


def _triage_queryset(user):
    return TriageFeedback.objects.visible_to(user).select_related(
        "author", "triage__patient"
    )


def _record_queryset(user):
    return (
        ProgressNote.objects.visible_to(user)
        .filter(confirmed_at__isnull=False)
        .select_related("confirmed_by", "patient")
    )


def _from_triage(feedback):
    return {
        "kind": KIND_TRIAGE,
        "subject": f"Triagem - {student_patient_label(feedback.triage.patient)}",
        "author": _author_name(feedback.author),
        "moment": feedback.created_at,
        "changed": feedback.updated_at,
    }


def _from_record(note):
    return {
        "kind": KIND_RECORD,
        "subject": f"Prontuário - {student_patient_label(note.patient)}",
        "author": _author_name(note.confirmed_by),
        "moment": note.confirmed_at,
        "changed": note.updated_at,
    }


def triage_feedbacks(user):
    return [_from_triage(feedback) for feedback in _triage_queryset(user)]


def record_feedbacks(user):
    return [_from_record(note) for note in _record_queryset(user)]


def all_feedbacks(user):
    received = triage_feedbacks(user) + record_feedbacks(user)
    received.sort(key=lambda item: item["moment"], reverse=True)
    return received


def latest_feedback(user):
    candidates = []

    latest_triage = (
        _triage_queryset(user).order_by("-updated_at", "-created_at", "-pk").first()
    )
    if latest_triage is not None:
        candidates.append(_from_triage(latest_triage))

    latest_record = (
        _record_queryset(user).order_by("-updated_at", "-confirmed_at", "-pk").first()
    )
    if latest_record is not None:
        candidates.append(_from_record(latest_record))

    if not candidates:
        return None

    return max(candidates, key=lambda item: max(item["moment"], item["changed"]))
