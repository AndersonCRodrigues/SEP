import re
from datetime import timedelta
from decimal import Decimal
from html import unescape

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.contrib.auth.models import Group
from django.test import SimpleTestCase, TestCase
from django.urls import reverse
from django.utils import timezone

from audit.models import SecurityLog
from core.models import CustomUser

from .models import BackupRecord, ServerStatus
from .views import BACKUP_LEVELS, BACKUP_TITLES, SecurityLogView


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
                escopo=f"Escopo {index}", status=status, executado_em=when
            )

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
                executado_em=None
                if minutes is None
                else self.now - timedelta(minutes=minutes),
            )
            for minutes in minutes_ago
        )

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
        self.assertEqual(
            [(a["kind"], a["when"]) for a in activities],
            [
                ("security", self.now - timedelta(minutes=1)),
                ("security", self.now - timedelta(minutes=2)),
                ("security", self.now - timedelta(minutes=3)),
                ("backup", None),
            ],
        )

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


class SecurityLogPaginationTests(TestCase):
    TOTAL = 25

    def setUp(self):
        login_superadmin(self.client)
        SecurityLog.objects.all().delete()

    def make_logs(self, term):
        SecurityLog.objects.bulk_create(
            SecurityLog(action=SecurityLog.Action.LOGIN, detail=f"{term} {i}")
            for i in range(self.TOTAL)
        )

    def get(self, query):
        return self.client.get(reverse("superadmin:logs") + query)

    @staticmethod
    def page_links(response):
        mobile, desktop = response.content.decode().split('class="desktop-page"', 1)
        return {
            control: [unescape(href) for href in re.findall(r'href="(\?[^"]*)"', html)]
            for control, html in (("mobile", mobile), ("desktop", desktop))
        }

    def follow_each_control(self, response):
        followed = {}
        for control, links in self.page_links(response).items():
            self.assertEqual(len(links), 1, f"controle {control}: {links}")
            followed[control] = self.get(links[0])
        return followed

    def assert_search_kept(self, response, term, page):
        context = response.context
        self.assertEqual(context["search"], term)
        self.assertEqual(context["page_obj"].number, page)
        self.assertEqual(context["page_obj"].paginator.count, self.TOTAL)

    def test_term_with_special_chars_survives_next_and_previous(self):
        for term in ("a&b", "a b", "a+b", "100%", "a#b", "a=b", "ação"):
            with self.subTest(term=term):
                self.make_logs(term)
                first = self.client.get(reverse("superadmin:logs"), {"q": term})
                self.assert_search_kept(first, term, 1)

                for control, second in self.follow_each_control(first).items():
                    with self.subTest(next_from=control):
                        self.assert_search_kept(second, term, 2)

                        for back_control, back in self.follow_each_control(
                            second
                        ).items():
                            with self.subTest(previous_from=back_control):
                                self.assert_search_kept(back, term, 1)

    def test_page_param_is_replaced_not_duplicated(self):
        self.make_logs("a&b")
        response = self.get("?q=a%26b&page=2")
        self.assertEqual(
            self.page_links(response),
            {"mobile": ["?q=a%26b&page=1"], "desktop": ["?q=a%26b&page=1"]},
        )

    def test_empty_search_and_no_results(self):
        self.make_logs("evento")
        empty = self.get("?q=")
        self.assertEqual(empty.status_code, 200)
        self.assertEqual(empty.context["search"], "")
        self.assertGreaterEqual(SecurityLog.objects.count(), self.TOTAL)
        self.assertEqual(
            empty.context["page_obj"].paginator.count, SecurityLog.objects.count()
        )
        self.assertEqual(len(empty.context["logs"]), SecurityLogView.paginate_by)

        none = self.get("?q=nada-encontrado")
        self.assertEqual(none.context["page_obj"].paginator.count, 0)
        self.assertContains(none, "Nenhum log encontrado.")
        self.assertEqual(self.page_links(none), {"mobile": [], "desktop": []})

    def test_search_value_is_escaped_in_html(self):
        term = '"><b>x'
        self.make_logs(term)
        response = self.client.get(reverse("superadmin:logs"), {"q": term})
        self.assertNotContains(response, '"><b>x')
        self.assertContains(response, "&quot;&gt;&lt;b&gt;x")


class SecurityLogActionLabelTests(SimpleTestCase):
    def test_every_label_finds_its_own_code(self):
        for action in SecurityLog.Action:
            with self.subTest(action=action.label):
                self.assertIn(
                    action.value, SecurityLog.Action.codes_matching(action.label)
                )

    def test_label_ignores_case_and_accents(self):
        for term in ("criacao", "CRIAÇÃO", "Criação"):
            with self.subTest(term=term):
                self.assertEqual(
                    SecurityLog.Action.codes_matching(term),
                    [SecurityLog.Action.CREATE],
                )

    def test_raw_code_is_not_a_label(self):
        self.assertEqual(SecurityLog.Action.codes_matching("LF"), [])


class SecurityLogSearchTests(TestCase):
    def setUp(self):
        login_superadmin(self.client)
        SecurityLog.objects.all().delete()

    def make_log(self, action, **fields):
        return SecurityLog.objects.create(action=action, **fields)

    def search(self, term):
        response = self.client.get(reverse("superadmin:logs"), {"q": term})
        return {log.pk for log in response.context["logs"]}

    def test_label_finds_log_with_empty_detail_and_other_identifier(self):
        log = self.make_log(
            SecurityLog.Action.LOGIN_FAILED, user_identifier="outra@sep.test"
        )
        self.assertEqual(self.search("Falha de login"), {log.pk})

    def test_label_ignores_case_accents_and_extra_spaces(self):
        log = self.make_log(SecurityLog.Action.PERMISSION_CHANGE)
        self.assertEqual(self.search("  mudanca   DE permissao "), {log.pk})

    def test_partial_label_matches_every_action_containing_it(self):
        login = self.make_log(SecurityLog.Action.LOGIN)
        failed = self.make_log(SecurityLog.Action.LOGIN_FAILED)
        self.make_log(SecurityLog.Action.LOGOUT)
        self.assertEqual(self.search("login"), {login.pk, failed.pk})

    def test_not_searchable_by_code_severity_or_target(self):
        self.make_log(
            SecurityLog.Action.LOGIN_FAILED,
            target_model="patient.Patient",
            target_id="12",
        )
        for term in ("LF", "Crítico", "patient.Patient"):
            with self.subTest(term=term):
                self.assertEqual(self.search(term), set())

    def test_accents_are_ignored_only_in_the_label(self):
        self.make_log(SecurityLog.Action.UPDATE, detail="revisão do prontuário")
        self.assertEqual(self.search("revisao"), set())

    def test_detail_and_identifier_still_searchable(self):
        by_detail = self.make_log(SecurityLog.Action.UPDATE, detail="prontuário 42")
        by_user = self.make_log(
            SecurityLog.Action.UPDATE, user_identifier="ana@sep.test"
        )
        self.assertEqual(self.search("prontuário 42"), {by_detail.pk})
        self.assertEqual(self.search("ana@sep"), {by_user.pk})

    def test_empty_term_lists_everything(self):
        logs = {self.make_log(action).pk for action in SecurityLog.Action}
        self.assertEqual(self.search(""), logs)

    def test_search_field_promises_event_or_user_on_both_layouts(self):
        response = self.client.get(reverse("superadmin:logs"))
        self.assertContains(response, 'placeholder="Buscar por evento ou usuário"')
        self.assertContains(response, 'placeholder="Buscar por evento ou usuário..."')
