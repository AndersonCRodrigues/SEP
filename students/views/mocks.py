def record_status(note):
    # TODO: dado mockado. O produto ainda não definiu o critério de "Revisar"
    # contra "Pendente"; por ora segue a confirmação do supervisor.
    if note.pending_confirmation:
        return "Pendente", "danger"
    return "Revisar", "success"
