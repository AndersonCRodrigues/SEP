def referral_status(case, today):
    # TODO: dado mockado. O CaseAssignment não guarda quem encaminhou nem a
    # confirmação; trocar quando o encaminhamento ganhar esses campos.
    if case.start_date == today:
        return {
            "situation": "Aguardando confirmação",
            "label": "Pendente",
            "level": "danger",
        }
    return {
        "situation": "Encaminhado por Supervisor geral",
        "label": "Ativo",
        "level": "success",
    }


def record_status(note):
    # TODO: dado mockado. O produto ainda não definiu o critério de "Revisar"
    # contra "Pendente"; por ora segue a confirmação do supervisor.
    if note.pending_confirmation:
        return "Pendente", "danger"
    return "Revisar", "success"
