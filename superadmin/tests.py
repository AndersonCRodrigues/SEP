from datetime import timedelta
from decimal import Decimal
from functools import partial

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.contrib.auth.models import Group
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from audit.models import SecurityLog
from core.models import CustomUser

from .models import BackupRecord, ServerStatus
from .views import BACKUP_LEVELS, BACKUP_TITLES

EXPECTED = {
    BackupRecord.Status.CONCLUIDO: (
        "Backup automático concluído",
        "Concluído",
        "success",
    ),
    BackupRecord.Status.AGENDADO: ("Backup agendado", "Agendado", "neutral"),
    BackupRecord.Status.FALHOU: ("Falha no backup", "Falhou", "danger"),
}


def login_superadmin(client):
    user = CustomUser.objects.create_user(
        email="ti@sep.test",
        password="senha-de-teste",  # nosec B106
        first_name="Equipe",
        last_name="TI",
        role=CustomUser.Role.SUPERADMIN,
    )
    user.groups.add(Group.objects.get_or_create(name="Superadmin")[0])
    client.force_login(user)


def make_server(**fields):
    data = {
        "nome": "Servidor X",
        "uptime_percent": 99,
        "cpu_percent": 10,
        "memoria_percent": 10,
        "health": ServerStatus.Health.ATENCAO,
    }
    return ServerStatus(**{**data, **fields})


def make_legacy(backups):
    backups.update(
        executado_em=None,
        agendado_para=None,
        created_at=None,
        date_unknown=True,
    )


class BackupStatusMapTests(SimpleTestCase):
    def test_expected_table_covers_every_status(self):
        self.assertEqual(set(EXPECTED), set(BackupRecord.Status))

    def test_titles_and_levels_match_expected(self):
        for status, (title, _label, level) in EXPECTED.items():
            with self.subTest(status=status):
                self.assertEqual(BACKUP_TITLES[status], title)
                self.assertEqual(BACKUP_LEVELS[status], level)


class BackupStatusScreensTests(TestCase):
    def setUp(self):
        login_superadmin(self.client)
        when = timezone.now() + timedelta(minutes=5)
        for index, status in enumerate(BackupRecord.Status, start=1):
            BackupRecord.objects.create(
                escopo=f"Escopo {index}",
                status=status,
                executado_em=when,
                agendado_para=when,
            )
        SecurityLog.objects.all().delete()

    @staticmethod
    def backup_activities(response):
        return {
            (a["title"], a["label"], a["level"])
            for a in response.context["activities"]
            if a["kind"] == "backup"
        }

    def test_home_shows_expected_title_and_badge_per_status(self):
        response = self.client.get(reverse("superadmin:home"))
        self.assertEqual(self.backup_activities(response), set(EXPECTED.values()))

    def test_backups_page_renders_expected_badge_per_record(self):
        response = self.client.get(reverse("superadmin:backups"))
        for row in response.context["rows"]:
            _title, label, level = EXPECTED[row["backup"].status]
            with self.subTest(escopo=row["backup"].escopo):
                self.assertEqual((row["label"], row["level"]), (label, level))
        for _title, label, _level in EXPECTED.values():
            self.assertContains(response, f'">{label}</span>')

    def test_unknown_status_does_not_break_screens(self):
        BackupRecord.objects.create(
            escopo="Escopo legado",
            status="XX",
            executado_em=timezone.now() + timedelta(minutes=10),
        )
        home = self.client.get(reverse("superadmin:home"))
        self.assertEqual(home.status_code, 200)
        self.assertIn(
            ("Backup com situação desconhecida", "XX", "neutral"),
            self.backup_activities(home),
        )
        backups = self.client.get(reverse("superadmin:backups"))
        self.assertEqual(backups.status_code, 200)


class ServerAlertMessageTests(SimpleTestCase):
    def test_offline_reports_unavailability(self):
        server = make_server(health=ServerStatus.Health.OFFLINE)
        self.assertEqual(
            server.alert_message(), "Servidor X indisponível, sem resposta."
        )

    def test_attention_by_memory(self):
        server = make_server(memoria_percent=ServerStatus.MEMORY_LIMIT_PERCENT + 1)
        self.assertEqual(
            server.metrics_over_limit(), [("Memória", server.memoria_percent)]
        )

    def test_attention_by_cpu(self):
        server = make_server(cpu_percent=ServerStatus.CPU_LIMIT_PERCENT + 1)
        self.assertEqual(server.metrics_over_limit(), [("CPU", server.cpu_percent)])

    def test_attention_without_metric_is_neutral(self):
        self.assertEqual(make_server().alert_message(), "Servidor X em atenção.")


class HomeAlertTests(TestCase):
    def setUp(self):
        login_superadmin(self.client)

    def home(self):
        return self.client.get(reverse("superadmin:home")).context

    @staticmethod
    def open_alerts(context):
        return next(
            i["value"] for i in context["indicators"] if i["label"] == "Alertas abertos"
        )

    def test_offline_alone_is_counted_and_shown(self):
        make_server(nome="Saudável", health=ServerStatus.Health.SAUDAVEL).save()
        make_server(nome="Fora do ar", health=ServerStatus.Health.OFFLINE).save()
        context = self.home()
        self.assertEqual(self.open_alerts(context), 1)
        self.assertEqual(context["alert_server"].nome, "Fora do ar")
        self.assertEqual(
            context["alert_message"], "Fora do ar indisponível, sem resposta."
        )

    def test_offline_has_priority_over_attention(self):
        make_server(nome="A em atenção").save()
        make_server(nome="Z fora do ar", health=ServerStatus.Health.OFFLINE).save()
        context = self.home()
        self.assertEqual(self.open_alerts(context), 2)
        self.assertEqual(context["alert_server"].nome, "Z fora do ar")
        self.assertEqual(
            context["alert_message"], "Z fora do ar indisponível, sem resposta."
        )

    def test_all_healthy_keeps_no_alert(self):
        make_server(health=ServerStatus.Health.SAUDAVEL).save()
        context = self.home()
        self.assertEqual(self.open_alerts(context), 0)
        self.assertIsNone(context["alert_server"])
        self.assertEqual(context["alert_message"], "Nenhum alerta ativo no momento.")


class ServerPercentRangeTests(TestCase):
    INTEGER_CASES = {-1: False, 0: True, 50: True, 100: True, 101: False}
    UPTIME_CASES = {
        "-0.01": False,
        "0": True,
        "99.99": True,
        "100.00": True,
        "100.01": False,
    }

    def assert_range(self, field, cases):
        for value, accepted in cases.items():
            with self.subTest(field=field, value=value):
                server = make_server(**{field: value})
                if accepted:
                    server.full_clean()
                    continue
                with self.assertRaises(ValidationError) as caught:
                    server.full_clean()
                self.assertIn(field, caught.exception.message_dict)

    def test_full_clean_accepts_only_0_to_100(self):
        for field in ("cpu_percent", "memoria_percent"):
            self.assert_range(field, self.INTEGER_CASES)
        self.assert_range(
            "uptime_percent",
            {Decimal(value): ok for value, ok in self.UPTIME_CASES.items()},
        )

    def test_database_rejects_out_of_range_on_every_write_path(self):
        make_server().save()
        writes = {
            "save": lambda: make_server(cpu_percent=101).save(),
            "bulk_create": lambda: ServerStatus.objects.bulk_create(
                [make_server(memoria_percent=101)]
            ),
            "update": lambda: ServerStatus.objects.update(
                uptime_percent=Decimal("100.01")
            ),
            "uptime negativo": lambda: make_server(
                uptime_percent=Decimal("-0.01")
            ).save(),
        }
        for path, write in writes.items():
            with self.subTest(path=path):
                with self.assertRaises(IntegrityError), transaction.atomic():
                    write()

    def test_database_accepts_the_limits(self):
        make_server(
            uptime_percent=Decimal("100.00"), cpu_percent=100, memoria_percent=0
        ).save()
        make_server(
            uptime_percent=Decimal("0"), cpu_percent=0, memoria_percent=100
        ).save()
        self.assertEqual(ServerStatus.objects.count(), 2)


class HomeRecentActivitiesTests(TestCase):
    TEN_DAYS = 60 * 24 * 10

    def setUp(self):
        login_superadmin(self.client)
        SecurityLog.objects.all().delete()
        self.now = timezone.now()

    def make_logs(self, *minutes_ago):
        for minutes in minutes_ago:
            log = SecurityLog.objects.create(
                action=SecurityLog.Action.LOGIN, detail=f"log {minutes}"
            )
            SecurityLog.objects.filter(pk=log.pk).update(
                created_at=self.now - timedelta(minutes=minutes)
            )

    def make_backups(self, *minutes_ago):
        BackupRecord.objects.bulk_create(
            BackupRecord(
                escopo=f"backup {minutes}",
                status=BackupRecord.Status.CONCLUIDO,
                executado_em=self.now - timedelta(minutes=minutes or 0),
            )
            for minutes in minutes_ago
        )
        make_legacy(BackupRecord.objects.filter(escopo="backup None"))

    def activities(self):
        return self.client.get(reverse("superadmin:home")).context["activities"]

    def test_recent_logs_win_over_old_and_undated_backups(self):
        self.make_logs(1, 2, 3, 4, 5)
        self.make_backups(self.TEN_DAYS, self.TEN_DAYS, self.TEN_DAYS, None)
        activities = self.activities()
        self.assertEqual(len(activities), 5)
        self.assertEqual({a["kind"] for a in activities}, {"security"})

    def test_undated_backup_never_ahead_of_dated(self):
        self.make_logs(1, 2, 3)
        self.make_backups(None)
        activities = self.activities()
        self.assertEqual([a["kind"] for a in activities][-1], "backup")
        self.assertIsNone(activities[-1]["when"])

    def test_fewer_than_five_candidates_keeps_all_and_undated_last(self):
        self.make_logs(10, 20)
        self.make_backups(15, None)
        activities = self.activities()
        self.assertEqual(
            [(a["kind"], a["when"] is None) for a in activities],
            [
                ("security", False),
                ("backup", False),
                ("security", False),
                ("backup", True),
            ],
        )

    def test_sources_are_mixed_by_date(self):
        self.make_logs(2, 4, 6)
        self.make_backups(1, 3, 5)
        activities = self.activities()
        self.assertEqual(
            [a["kind"] for a in activities],
            ["backup", "security", "backup", "security", "backup"],
        )

    def test_many_undated_backups_do_not_hide_a_dated_one(self):
        self.make_backups(None, None, None, None, None, None, self.TEN_DAYS)
        activities = self.activities()
        self.assertIsNotNone(activities[0]["when"])


class BackupDateRulesTests(TestCase):
    Status = BackupRecord.Status
    CASES = (
        (Status.CONCLUIDO, (), False),
        (Status.CONCLUIDO, ("agendado_para",), False),
        (Status.CONCLUIDO, ("executado_em",), True),
        (Status.AGENDADO, (), False),
        (Status.AGENDADO, ("executado_em",), False),
        (Status.AGENDADO, ("agendado_para",), True),
        (Status.FALHOU, (), False),
        (Status.FALHOU, ("executado_em",), True),
        (Status.FALHOU, ("agendado_para",), True),
    )

    @staticmethod
    def make_backup(status, filled=(), **extra):
        dates = {field: timezone.now() for field in filled}
        return BackupRecord(escopo="Banco", status=status, **dates, **extra)

    def test_full_clean_requires_the_date_of_each_status(self):
        for status, filled, accepted in self.CASES:
            with self.subTest(status=status, filled=filled):
                backup = self.make_backup(status, filled)
                if accepted:
                    backup.full_clean()
                    continue
                with self.assertRaises(ValidationError):
                    backup.full_clean()

    def assert_write(self, write, accepted):
        if accepted:
            write()
            return
        with self.assertRaises(IntegrityError), transaction.atomic():
            write()

    def test_database_enforces_the_rule_on_save_and_bulk_create(self):
        for status, filled, accepted in self.CASES:
            with self.subTest(status=status, filled=filled, path="save"):
                backup = self.make_backup(status, filled)
                self.assert_write(backup.save, accepted)
            with self.subTest(status=status, filled=filled, path="bulk_create"):
                batch = [self.make_backup(status, filled)]
                self.assert_write(
                    partial(BackupRecord.objects.bulk_create, batch), accepted
                )

    def test_update_cannot_remove_the_required_date(self):
        self.make_backup(self.Status.CONCLUIDO, ("executado_em",)).save()
        with self.assertRaises(IntegrityError), transaction.atomic():
            BackupRecord.objects.update(executado_em=None)

    def test_legacy_without_date_stays_visible_and_last(self):
        login_superadmin(self.client)
        SecurityLog.objects.all().delete()
        self.make_backup(self.Status.CONCLUIDO, ("executado_em",)).save()
        make_legacy(BackupRecord.objects.all())
        for status, filled in (
            (self.Status.CONCLUIDO, ("executado_em",)),
            (self.Status.AGENDADO, ("agendado_para",)),
            (self.Status.FALHOU, ("executado_em",)),
        ):
            self.make_backup(status, filled).save()
        SecurityLog.objects.all().delete()

        page = self.client.get(reverse("superadmin:backups"))
        self.assertEqual(len(page.context["rows"]), 4)
        self.assertTrue(page.context["rows"][-1]["backup"].date_unknown)
        self.assertContains(page, "Data desconhecida", count=2)

        home = self.client.get(reverse("superadmin:home"))
        backups = [a for a in home.context["activities"] if a["kind"] == "backup"]
        self.assertEqual(len(backups), 4)
        self.assertIsNone(backups[-1]["when"])
        self.assertIn("data desconhecida", backups[-1]["detail"])

    def test_new_record_cannot_use_the_legacy_marker(self):
        for status in self.Status:
            with self.subTest(status=status):
                backup = self.make_backup(status, date_unknown=True)
                with self.assertRaises(ValidationError):
                    backup.full_clean()
                with self.assertRaises(IntegrityError), transaction.atomic():
                    backup.save()

    def test_failure_shows_where_it_happened(self):
        login_superadmin(self.client)
        cases = {
            ("executado_em",): "Banco — falha na execução",
            ("executado_em", "agendado_para"): "Banco — falha na execução",
            ("agendado_para",): "Banco — falha no agendamento",
        }
        for filled, expected in cases.items():
            with self.subTest(filled=filled):
                BackupRecord.objects.all().delete()
                self.make_backup(self.Status.FALHOU, filled).save()
                SecurityLog.objects.all().delete()
                page = self.client.get(reverse("superadmin:backups"))
                self.assertContains(page, expected, count=2)
                home = self.client.get(reverse("superadmin:home"))
                self.assertContains(home, expected, count=2)

    def test_future_schedule_does_not_stay_on_top_of_home(self):
        login_superadmin(self.client)
        for status in (self.Status.AGENDADO, self.Status.FALHOU):
            with self.subTest(status=status):
                BackupRecord.objects.all().delete()
                BackupRecord.objects.create(
                    escopo="Banco",
                    status=status,
                    agendado_para=timezone.now() + timedelta(days=5),
                )
                SecurityLog.objects.all().delete()
                url = reverse("superadmin:home")
                first = self.client.get(url).context["activities"][0]
                self.assertEqual(first["kind"], "backup")
                SecurityLog.objects.create(action=SecurityLog.Action.LOGIN)
                kinds = [a["kind"] for a in self.client.get(url).context["activities"]]
                self.assertEqual(kinds, ["security", "backup"])
