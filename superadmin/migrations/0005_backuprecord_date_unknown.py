from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("superadmin", "0004_alter_serverstatus_cpu_percent_and_more")]

    operations = [
        migrations.AddField(
            model_name="backuprecord",
            name="date_unknown",
            field=models.BooleanField(
                default=False, editable=False, verbose_name="Data desconhecida"
            ),
        ),
    ]