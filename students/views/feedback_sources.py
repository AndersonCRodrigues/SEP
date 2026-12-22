from patient.models import ProgressNote
from triage.models import TriageFeedback
from utils.masking import student_patient_label

from ..models import FeedbackRead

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


def _from_triage(feedback, read_at=None):
    return {
        "kind": KIND_TRIAGE,
        "subject": f"Triagem - {student_patient_label(feedback.triage.patient)}",
        "author": _author_name(feedback.author),
        "moment": feedback.created_at,
        "changed": feedback.updated_at,
        "read_at": read_at,
    }


def _from_record(note, read_at=None):
    return {
        "kind": KIND_RECORD,
        "subject": f"Prontuário - {student_patient_label(note.patient)}",
        "author": _author_name(note.confirmed_by),
        "moment": note.confirmed_at,
        "changed": note.updated_at,
        "read_at": read_at,
    }


def triage_feedbacks(user):
    items = list(_triage_queryset(user))
    reads = FeedbackRead.triage_reads_for(user, [item.pk for item in items])
    return [_from_triage(feedback, reads.get(feedback.pk)) for feedback in items]


def record_feedbacks(user):
    notes = list(_record_queryset(user))
    reads = FeedbackRead.note_reads_for(user, [note.pk for note in notes])
    return [_from_record(note, reads.get(note.pk)) for note in notes]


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
        candidates.append((latest_triage, _from_triage(latest_triage)))

    latest_record = (
        _record_queryset(user).order_by("-updated_at", "-confirmed_at", "-pk").first()
    )
    if latest_record is not None:
        candidates.append((latest_record, _from_record(latest_record)))

    if not candidates:
        return None

    obj, chosen = max(
        candidates,
        key=lambda pair: max(pair[1]["moment"], pair[1]["changed"]),
    )
    if chosen["kind"] == KIND_TRIAGE:
        chosen["read_at"] = FeedbackRead.triage_reads_for(user, [obj.pk]).get(obj.pk)
    else:
        chosen["read_at"] = FeedbackRead.note_reads_for(user, [obj.pk]).get(obj.pk)
    return chosen
