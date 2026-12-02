from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("superadmin", "0007_backuprecord_backuprecord_concluido_has_date_and_more")
    ]

    operations = [
        migrations.AddField(
            model_name="backuprecord",
            name="created_at",
            field=models.DateTimeField(null=True, verbose_name="Criado em"),
        ),
        migrations.AlterField(
            model_name="backuprecord",
            name="created_at",
            field=models.DateTimeField(
                auto_now_add=True, null=True, verbose_name="Criado em"
            ),
        ),
    ]
