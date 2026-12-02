from django.db import migrations
from django.db.models import F


def fill_execution_date(apps, schema_editor):
    BackupRecord = apps.get_model("superadmin", "BackupRecord")
    BackupRecord.objects.filter(
        status="OK", executado_em__isnull=True, agendado_para__isnull=False
    ).update(executado_em=F("agendado_para"), date_unknown=False)


class Migration(migrations.Migration):
    dependencies = [("superadmin", "0008_backuprecord_created_at")]

    operations = [
        migrations.RunPython(fill_execution_date, migrations.RunPython.noop)
    ]
