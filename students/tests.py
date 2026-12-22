import os
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command
from django.db import DatabaseError, IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from areas.models import AreaActing
from core.models import CustomUser
from patient.models import Patient, ProgressNote
from students.models import Advising, CaseAssignment, FeedbackRead, Student
from students.views.feedbacks import feedback_status
from teacher.models import Teacher
from triage.models import TriageFeedback, TriageRecord

SYNC_PATH = "students.views.account.sincronizar_grupo"
EMAIL_ALUNO = "novo.aluno@teste.com"
ENDERECO = {
    "telefone": "21999999999",
    "logradouro": "Rua de Teste",
    "number": "10",
    "complement": "",
    "bairro": "Centro",
    "municipality": "Maricá",
    "city": "Maricá",
    "state": "RJ",
    "cep": "24900-000",
}


def campos_do_modelo(model, dados):
    nomes = {campo.name for campo in model._meta.get_fields()}
    return {chave: valor for chave, valor in dados.items() if chave in nomes}


class CadastrarAlunoTransacaoTests(TestCase):
    def setUp(self):
        self.operador = CustomUser.objects.create_superuser(
            email="coordenador@teste.com",
            password="Senha@12345",  # nosec B106
            first_name="Coordenador",
            last_name="Teste",
            cpf="11144477735",
            **campos_do_modelo(CustomUser, ENDERECO),
        )
        self.client.force_login(self.operador)
        self.url = reverse("students:cadastrar")

    def dados_do_aluno(self, **extra):
        return {
            "email": EMAIL_ALUNO,
            "first_name": "Novo",
            "last_name": "Aluno",
            "cpf": "52998224725",
            "matricula": "2026001",
            "password1": "SenhaForte@2026",
            "password2": "SenhaForte@2026",
            **ENDERECO,
            **extra,
        }

    def post_com_falha_no_grupo(self, dados):
        with patch(SYNC_PATH, side_effect=DatabaseError("falha induzida")):
            return self.client.post(self.url, dados)

    def test_falha_no_grupo_nao_deixa_conta_parcial(self):
        resposta = self.post_com_falha_no_grupo(self.dados_do_aluno())

        self.assertEqual(resposta.status_code, 200)
        self.assertContains(resposta, "tente novamente")
        self.assertFalse(CustomUser.objects.filter(email=EMAIL_ALUNO).exists())
        self.assertFalse(Student.objects.filter(email=EMAIL_ALUNO).exists())

    def test_repetir_o_cadastro_depois_da_falha_funciona(self):
        dados = self.dados_do_aluno()
        self.post_com_falha_no_grupo(dados)

        resposta = self.client.post(self.url, dados)

        self.assertRedirects(
            resposta, reverse("supervisor:painel"), fetch_redirect_response=False
        )
        aluno = CustomUser.objects.get(email=EMAIL_ALUNO)
        self.assertTrue(aluno.groups.filter(name="Students").exists())

    def test_falha_no_grupo_desfaz_tambem_a_orientacao_inicial(self):
        professor = Teacher(
            email="professor@teste.com",
            first_name="Renata",
            last_name="Alves",
            cpf="39053344705",
            crp="05/10001",
            role=CustomUser.Role.PROFESSOR,
            **campos_do_modelo(Teacher, ENDERECO),
        )
        professor.set_password("Senha@12345")
        professor.save()
        dados = self.dados_do_aluno(current_advisor=professor.pk, periodo="2026.1")

        resposta = self.post_com_falha_no_grupo(dados)

        self.assertContains(resposta, "tente novamente")
        self.assertFalse(Advising.objects.filter(student__email=EMAIL_ALUNO).exists())
        self.assertFalse(Student.objects.filter(email=EMAIL_ALUNO).exists())


class FeedbackStatusUnitTests(TestCase):
    def setUp(self):
        self.base = timezone.now()

    def test_sem_leitura_apos_25_horas_continua_novo(self):
        criado = self.base - timedelta(hours=25)
        label, level = feedback_status(criado, criado, read_at=None)
        self.assertEqual((label, level), ("Novo", "warning"))

    def test_lido_pelo_destinatario_marca_como_lida(self):
        criado = self.base - timedelta(hours=25)
        lido = self.base - timedelta(hours=1)
        label, level = feedback_status(criado, criado, read_at=lido)
        self.assertEqual((label, level), ("Lida", "success"))

    def test_edicao_posterior_a_leitura_marca_como_editada(self):
        criado = self.base - timedelta(hours=5)
        lido = self.base - timedelta(hours=3)
        editado = self.base - timedelta(hours=2)
        label, level = feedback_status(criado, editado, read_at=lido)
        self.assertEqual((label, level), ("Editada", "danger"))

    def test_edicao_rapida_apos_leitura_tambem_marca_como_editada(self):
        criado = self.base - timedelta(seconds=30)
        lido = self.base - timedelta(seconds=20)
        editado = self.base - timedelta(seconds=10)
        label, level = feedback_status(criado, editado, read_at=lido)
        self.assertEqual((label, level), ("Editada", "danger"))

    def test_edicao_antes_da_primeira_leitura_nao_afirma_leitura(self):
        criado = self.base - timedelta(hours=30)
        editado = self.base - timedelta(hours=28)
        label, level = feedback_status(criado, editado, read_at=None)
        self.assertEqual((label, level), ("Editada", "danger"))

    def test_nova_leitura_apos_edicao_volta_para_lida(self):
        criado = self.base - timedelta(hours=30)
        editado = self.base - timedelta(hours=28)
        lido = self.base - timedelta(hours=1)
        label, level = feedback_status(criado, editado, read_at=lido)
        self.assertEqual((label, level), ("Lida", "success"))


class FeedbackReadStateTests(TestCase):
    def setUp(self):
        self.area = AreaActing.objects.create(nome="Psicologia Clínica")
        self.supervisor = self._criar_professor(
            email="supervisor.fb@teste.com",
            first_name="Carla",
            last_name="Mendes",
            cpf="10000000108",
            crp="05/20001",
            role=CustomUser.Role.SUPERVISOR,
        )
        self.aluno_a = self._criar_aluno(
            email="aluno.a@teste.com",
            first_name="Ana",
            last_name="Silva",
            cpf="10000000280",
            matricula="2026101",
        )
        self.aluno_b = self._criar_aluno(
            email="aluno.b@teste.com",
            first_name="Bruno",
            last_name="Souza",
            cpf="10000000361",
            matricula="2026102",
        )
        self.paciente_a = self._criar_paciente(
            email="paciente.a@teste.com",
            first_name="Carlos",
            last_name="Pereira",
            cpf="10000000442",
        )
        self.paciente_b = self._criar_paciente(
            email="paciente.b@teste.com",
            first_name="Daniela",
            last_name="Costa",
            cpf="10000000523",
        )

    def _criar_professor(self, **kwargs):
        professor = Teacher(**campos_do_modelo(Teacher, ENDERECO), **kwargs)
        professor.set_password("Senha@12345")
        professor.save()
        return professor

    def _criar_aluno(self, **kwargs):
        aluno = Student(**campos_do_modelo(Student, ENDERECO), **kwargs)
        aluno.set_password("Senha@12345")
        aluno.save()
        return aluno

    def _criar_paciente(self, **kwargs):
        paciente = Patient(**campos_do_modelo(Patient, ENDERECO), **kwargs)
        paciente.set_password("Senha@12345")
        paciente.save()
        return paciente

    def _designar_caso(self, aluno, paciente):
        if paciente.flow_status != Patient.FlowStatus.IN_TREATMENT:
            Patient.objects.filter(pk=paciente.pk).update(
                flow_status=Patient.FlowStatus.REFERRED
            )
            paciente.refresh_from_db()
        return CaseAssignment.objects.assign(aluno, paciente, acting_area=self.area)

    def _criar_feedback_triagem(self, aluno, paciente, horas_atras=0, texto="Parecer"):
        triagem = TriageRecord.objects.create(
            patient=paciente,
            student_author=aluno,
            chief_complaint="Queixa de teste",
        )
        feedback = TriageFeedback.objects.create(
            triage=triagem,
            author=self.supervisor,
            content=texto,
        )
        if horas_atras:
            momento = timezone.now() - timedelta(hours=horas_atras)
            TriageFeedback.objects.filter(pk=feedback.pk).update(
                created_at=momento, updated_at=momento
            )
            feedback.refresh_from_db()
        return feedback

    def _criar_nota_confirmada(self, aluno, paciente, horas_atras=0):
        momento = timezone.now() - timedelta(hours=horas_atras)
        nota = ProgressNote.objects.create(
            patient=paciente,
            student=aluno,
            acting_area=self.area,
            content="Evolução confirmada",
            session_date=timezone.localdate(),
            confirmed_by=self.supervisor,
            confirmed_at=momento,
        )
        ProgressNote.objects.filter(pk=nota.pk).update(
            confirmed_at=momento, updated_at=momento
        )
        nota.refresh_from_db()
        return nota

    def test_apos_25_horas_sem_abrir_nao_afirma_leitura(self):
        self._criar_feedback_triagem(self.aluno_a, self.paciente_a, horas_atras=25)
        self._designar_caso(self.aluno_a, self.paciente_a)
        self._criar_nota_confirmada(self.aluno_a, self.paciente_a, horas_atras=26)

        self.client.force_login(self.aluno_a)

        lista = self.client.get(reverse("students:feedbacks"))
        self.assertEqual(lista.status_code, 200)
        labels = [item["label"] for item in lista.context["feedbacks"]]
        self.assertEqual(labels, ["Novo", "Novo"])

        # Reabrir a listagem sem registro de leitura não marca os itens como lidos
        lista_novamente = self.client.get(reverse("students:feedbacks"))
        labels_novamente = [
            item["label"] for item in lista_novamente.context["feedbacks"]
        ]
        self.assertEqual(labels_novamente, ["Novo", "Novo"])

        # A home também não deve afirmar leitura
        home = self.client.get(reverse("students:home"))
        atividade_fb = next(
            a for a in home.context["activities"] if a["kind"] == "feedback"
        )
        self.assertEqual(atividade_fb["label"], "Novo")

    def test_dois_alunos_tem_estados_de_leitura_independentes_em_triagens(self):
        fb_a = self._criar_feedback_triagem(
            self.aluno_a, self.paciente_a, horas_atras=25, texto="Parecer A"
        )
        self._criar_feedback_triagem(
            self.aluno_b, self.paciente_b, horas_atras=25, texto="Parecer B"
        )

        # Apenas o Aluno A registra leitura do seu feedback
        FeedbackRead.mark_triage_feedback(self.aluno_a, fb_a)

        self.client.force_login(self.aluno_a)
        lista_a = self.client.get(reverse("students:feedbacks"))
        self.assertEqual(lista_a.context["feedbacks"][0]["label"], "Lida")

        # Aluno B sem leitura continua vendo Novo mesmo após 25h
        # e não herda o recibo de leitura do Aluno A mesmo consultando fb_a
        self.assertEqual(FeedbackRead.triage_reads_for(self.aluno_b, [fb_a.pk]), {})
        self.client.force_login(self.aluno_b)
        lista_b = self.client.get(reverse("students:feedbacks"))
        self.assertEqual(lista_b.context["feedbacks"][0]["label"], "Novo")

    def test_dois_alunos_compartilhando_prontuario_tem_leitura_por_destinatario(self):
        self._designar_caso(self.aluno_a, self.paciente_a)
        self._designar_caso(self.aluno_b, self.paciente_a)
        nota = self._criar_nota_confirmada(
            self.aluno_a, self.paciente_a, horas_atras=25
        )

        # Aluno A lê a evolução confirmada
        FeedbackRead.mark_progress_note(self.aluno_a, nota)

        self.client.force_login(self.aluno_a)
        lista_a = self.client.get(reverse("students:feedbacks"))
        self.assertEqual(lista_a.context["feedbacks"][0]["label"], "Lida")

        # Aluno B vê a mesma evolução ainda como Novo
        self.client.force_login(self.aluno_b)
        lista_b = self.client.get(reverse("students:feedbacks"))
        self.assertEqual(lista_b.context["feedbacks"][0]["label"], "Novo")

        # Edição posterior invalida a leitura do Aluno A
        ProgressNote.objects.filter(pk=nota.pk).update(
            content="Evolução revisada",
            updated_at=timezone.now() + timedelta(minutes=5),
        )
        self.client.force_login(self.aluno_a)
        lista_a_editada = self.client.get(reverse("students:feedbacks"))
        self.assertEqual(lista_a_editada.context["feedbacks"][0]["label"], "Editada")

    def test_edicao_posterior_invalida_leitura_ate_nova_leitura(self):
        fb = self._criar_feedback_triagem(
            self.aluno_a, self.paciente_a, horas_atras=25, texto="Versão 1"
        )
        url_lista = reverse("students:feedbacks")

        FeedbackRead.mark_triage_feedback(self.aluno_a, fb)

        self.client.force_login(self.aluno_a)
        lista_lida = self.client.get(url_lista)
        self.assertEqual(lista_lida.context["feedbacks"][0]["label"], "Lida")

        # Edição posterior pelo supervisor
        edicao = timezone.now() + timedelta(seconds=10)
        TriageFeedback.objects.filter(pk=fb.pk).update(
            content="Versão 2 editada",
            updated_at=edicao,
        )

        lista_editada = self.client.get(url_lista)
        self.assertEqual(lista_editada.context["feedbacks"][0]["label"], "Editada")

        home_editada = self.client.get(reverse("students:home"))
        atividade_fb = next(
            a for a in home_editada.context["activities"] if a["kind"] == "feedback"
        )
        self.assertEqual(atividade_fb["label"], "Editada")

        # Nova leitura após a edição volta para Lida
        FeedbackRead.mark_triage_feedback(
            self.aluno_a, fb, read_at=edicao + timedelta(seconds=5)
        )
        lista_relida = self.client.get(url_lista)
        self.assertEqual(lista_relida.context["feedbacks"][0]["label"], "Lida")

    def test_feedback_read_exige_exatamente_um_alvo(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            FeedbackRead.objects.create(recipient=self.aluno_a)

        fb = self._criar_feedback_triagem(self.aluno_a, self.paciente_a)
        nota = self._criar_nota_confirmada(self.aluno_a, self.paciente_a)
        with self.assertRaises(IntegrityError), transaction.atomic():
            FeedbackRead.objects.create(
                recipient=self.aluno_a,
                triage_feedback=fb,
                progress_note=nota,
            )


class FeedbacksAreaAlunoTests(TestCase):
    URL = "students:area_feedbacks"
    NOMES_MOCKADOS = (
        "Camila Duarte",
        "Rafael Nunes",
        "Ana Beatriz",
        "Renata Alvez",
        "Marcos Lima",
    )

    @classmethod
    def setUpTestData(cls):
        with patch.dict(os.environ, {"NODE_ENV": "dev"}):
            call_command("populate_users", roles=["PR", "SV"], stdout=StringIO())
            call_command("populate_student_home", stdout=StringIO())
        cls.aluno_com_dados = Student.objects.get(email="aluno.demo@teste.com")
        cls.aluno_vazio = Student.objects.get(email="aluno.vazio@teste.com")

    def test_aluno_sem_feedback_ve_estado_vazio_e_nao_ve_dados_de_outro(self):
        self.client.force_login(self.aluno_vazio)

        resposta = self.client.get(reverse(self.URL))

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.context["feedbacks"], [])
        self.assertContains(resposta, "Você ainda não recebeu feedbacks.")
        self.assertNotContains(resposta, "José")
        for nome in self.NOMES_MOCKADOS:
            self.assertNotContains(resposta, nome)

    def test_aluno_com_dados_ve_so_os_proprios_feedbacks(self):
        self.client.force_login(self.aluno_com_dados)

        resposta = self.client.get(reverse(self.URL))

        assuntos = sorted(f["subject"] for f in resposta.context["feedbacks"])
        self.assertEqual(len(assuntos), 4)
        self.assertTrue(assuntos[0].startswith("Prontuário - Ana"))
        self.assertTrue(all(a.startswith("Triagem - José") for a in assuntos[1:]))

    def test_rota_alternativa_e_oficial_mostram_o_mesmo_conjunto(self):
        self.client.force_login(self.aluno_com_dados)

        alternativa = self.client.get(reverse(self.URL)).context["feedbacks"]
        oficial = self.client.get(reverse("students:feedbacks")).context["feedbacks"]

        self.assertEqual(
            [(f["subject"], f["author"]) for f in alternativa],
            [(f["subject"], f["author"]) for f in oficial],
        )

    def test_falha_de_banco_mostra_erro_em_vez_de_dados_fixos(self):
        self.client.force_login(self.aluno_com_dados)

        with patch.object(
            TriageFeedback.objects.__class__,
            "visible_to",
            side_effect=DatabaseError("falha induzida"),
        ):
            resposta = self.client.get(reverse(self.URL))

        self.assertContains(resposta, "Não foi possível carregar os feedbacks agora.")
        for nome in self.NOMES_MOCKADOS:
            self.assertNotContains(resposta, nome)

    def test_acesso_anonimo_e_de_outro_perfil_continua_bloqueado(self):
        url = reverse(self.URL)
        self.assertRedirects(
            self.client.get(url),
            f"{reverse('login')}?next={url}",
            fetch_redirect_response=False,
        )

        supervisor = Teacher.objects.filter(role=CustomUser.Role.SUPERVISOR).first()
        self.client.force_login(supervisor)
        self.assertRedirects(
            self.client.get(url),
            reverse("supervisor:home"),
            fetch_redirect_response=False,
        )
