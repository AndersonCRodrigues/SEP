from django.db import migrations

DATE_FIELDS_BY_STATUS = {
    "OK": ("executado_em",),
    "AG": ("agendado_para",),
    "ER": ("executado_em", "agendado_para"),
}


def mark_undated(apps, schema_editor):
    BackupRecord = apps.get_model("superadmin", "BackupRecord")
    for status, fields in DATE_FIELDS_BY_STATUS.items():
        missing = {f"{field}__isnull": True for field in fields}
        BackupRecord.objects.filter(status=status, **missing).update(date_unknown=True)


class Migration(migrations.Migration):
    dependencies = [("superadmin", "0005_backuprecord_date_unknown")]

    operations = [migrations.RunPython(mark_undated, migrations.RunPython.noop)]