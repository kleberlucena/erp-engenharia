"""Testes da cobrança e do salvamento. Nenhum teste fala com o Mercado Pago de verdade: a API é simulada.
Rodar: python manage.py test prf
"""
import datetime
import gzip
import hashlib
import hmac
import json
import os
import re
import tempfile
from decimal import Decimal
from pathlib import Path
from unittest import mock

from importlib import import_module

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.files.storage import FileSystemStorage
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import banco, cobranca, seguranca
from .models import Assinatura, Estado, Lote, Midia, Pagamento, Questao

User = get_user_model()
SEGREDO = "segredo-de-teste"
CONF = dict(PRF_COBRANCA_ATIVA="1", PRF_MP_ATIVO="1", PRF_PIX_CHAVE="", PRF_MP_ACCESS_TOKEN="TEST-token-falso", PRF_MP_WEBHOOK_SECRET=SEGREDO,
            PRF_SITE_URL="https://exemplo.test", PRF_PLANO_PRECO="29.90", PRF_PLANO_DIAS="30", PRF_CADASTRO_ABERTO="1")


def assinar(data_id, request_id, ts="1704908010", segredo=SEGREDO):
    manifesto = f"id:{data_id};request-id:{request_id};ts:{ts};"
    return f"ts={ts},v1=" + hmac.new(segredo.encode(), manifesto.encode(), hashlib.sha256).hexdigest()


def pagamento_mp(mp_id, ref, status="approved", valor=29.90, moeda="BRL"):
    return {"id": mp_id, "external_reference": ref, "status": status, "status_detail": "accredited",
            "transaction_amount": valor, "currency_id": moeda, "payment_type_id": "bank_transfer"}


@override_settings(**CONF)
class CobrancaTestes(TestCase):
    def setUp(self):
        self.u = User.objects.create_user("ana", "ana@exemplo.test", "Senha-forte-123")
        self.admin = User.objects.create_user("chefe", "c@exemplo.test", "Senha-forte-123", is_staff=True)
        self.client.force_login(self.u)

    def pedido(self, user=None):
        return Pagamento.objects.create(user=user or self.u, referencia="ref123", valor=Decimal("29.90"), dias=30)

    # ---- bloqueio
    @override_settings(PRF_AMOSTRA_QUESTOES="0")
    def test_sem_plano_e_sem_amostra_app_vai_para_planos_e_api_responde_402(self):
        self.assertRedirects(self.client.get(reverse("prf:app")), reverse("prf:planos"))
        self.assertEqual(self.client.get(reverse("prf:estado")).status_code, 402)
        self.assertEqual(self.client.get(reverse("prf:blog")).status_code, 402)
        self.assertEqual(self.client.get(reverse("prf:planos")).status_code, 200)
        self.assertEqual(self.client.post(reverse("prf:amostra"), '{"id": "b1"}',
                                          content_type="application/json").status_code, 402)

    # ---- visitante e amostra grátis (v19)
    def test_visitante_ve_pagina_inicial_publica(self):
        self.client.logout()
        r = self.client.get(reverse("prf:app"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "R$ 29,90")
        self.assertContains(r, reverse("prf:entrar"))
        self.assertContains(r, "Criar conta grátis")
        self.assertNotContains(r, "PRF_AMOSTRA")
        self.assertEqual(self.client.get(reverse("prf:estado")).status_code, 401)
        self.assertEqual(self.client.get(reverse("prf:blog")).status_code, 401)

    @override_settings(PRF_CADASTRO_ABERTO="0")
    def test_pagina_inicial_sem_cadastro_aberto_so_tem_entrar(self):
        self.client.logout()
        r = self.client.get(reverse("prf:app"))
        self.assertNotContains(r, "Criar conta")
        self.assertNotContains(r, "Preciso pagar para usar?")
        self.assertContains(r, "Entrar")

    @override_settings(PRF_COBRANCA_ATIVA="0", PRF_CADASTRO_ABERTO="0")
    def test_cobranca_desligada_visitante_tambem_ve_a_pagina_publica(self):
        self.client.logout()
        r = self.client.get(reverse("prf:app"))
        self.assertContains(r, "R$ 29,90")
        self.assertContains(r, "As assinaturas abrem em breve")
        self.assertNotContains(r, reverse("prf:cadastro"))
        self.assertRedirects(self.client.get(reverse("prf:sair")), reverse("prf:app"))

    @override_settings(PRF_PIX_CHAVE="", PRF_MP_ACCESS_TOKEN="")
    def test_sem_forma_de_pagamento_nao_promete_assinatura(self):
        self.client.logout()
        r = self.client.get(reverse("prf:app"))
        self.assertContains(r, "As assinaturas abrem em breve")
        self.assertContains(r, "Criar conta grátis")

    def test_pagina_publica_mostra_os_numeros_do_banco(self):
        self.client.logout()
        n = Questao.objects.count() // 100 * 100
        self.assertContains(self.client.get(reverse("prf:app")), "+" + f"{n:,}".replace(",", "."))
        Questao.objects.all().delete()
        self.assertNotContains(self.client.get(reverse("prf:app")), "questões comentadas</div>")

    def test_quem_se_cadastrou_sozinho_so_acessa_o_prf(self):
        from django.contrib.auth.models import Group
        from django.http import HttpResponse
        from django.test import RequestFactory

        from .seguranca import GRUPO, SomentePRF

        def abre(user, caminho):
            req = RequestFactory().get(caminho)
            req.user = user
            return SomentePRF(lambda _: HttpResponse("ok"))(req).status_code

        self.assertEqual(abre(self.u, "/obras/"), 200)  # quem não veio do cadastro aberto não muda
        grupo = Group.objects.create(name=GRUPO)
        self.u.groups.add(grupo)
        self.admin.groups.add(grupo)
        self.assertEqual(abre(self.u, "/obras/"), 302)
        self.assertEqual(abre(self.u, reverse("prf:planos")), 200)
        self.assertEqual(abre(self.admin, "/obras/"), 200)
        self.assertEqual(abre(AnonymousUser(), "/obras/"), 200)

    def test_logado_sem_plano_entra_na_amostra(self):
        r = self.client.get(reverse("prf:app"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "window.PRF_AMOSTRA=")
        self.assertContains(r, '"limite": 10')
        self.assertContains(r, '"cards": 10')
        j = self.client.get(reverse("prf:estado")).json()  # o progresso da amostra fica salvo
        self.assertEqual(j["amostra"], {"limite": 10, "usadas": 0})
        r = self.client.put(reverse("prf:estado"), '{"qa": {}}', content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get(reverse("prf:blog")).status_code, 402)  # blog é do plano completo
        self.assertContains(self.client.get(reverse("prf:planos")), "Você usou 0 de 10 questões hoje")

    # ---- plano grátis para quem é novo (v25)
    def test_pagina_publica_explica_o_plano_gratis_e_leva_ao_cadastro(self):
        self.client.logout()
        r = self.client.get(reverse("prf:app"))
        self.assertContains(r, "10 questões por dia")
        self.assertContains(r, "de qualquer matéria")
        self.assertContains(r, "10 flashcards")
        self.assertContains(r, "Já tenho conta")
        self.assertContains(r, reverse("prf:cadastro") + "?assinar=1")
        self.assertNotContains(r, "de Legislação de Trânsito</li>")
        self.assertRedirects(self.client.get(reverse("prf:planos")), reverse("prf:app") + "#preco")

    @override_settings(PRF_COBRANCA_ATIVA="0")
    def test_cobranca_desligada_nao_anuncia_plano_gratis(self):
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("prf:app")), "questões por dia")
        self.assertNotContains(self.client.get(reverse("prf:cadastro")), "questões por dia")

    def test_quem_escolheu_assinar_vai_para_o_pagamento_depois_do_cadastro(self):
        self.client.logout()
        url = reverse("prf:cadastro")
        r = self.client.get(url + "?assinar=1")
        self.assertContains(r, 'name="assinar" value="1"')
        self.assertContains(r, reverse("prf:entrar") + "?next=" + reverse("prf:planos"))
        self.assertContains(self.client.get(reverse("prf:entrar"), {"next": reverse("prf:planos")}), url + "?assinar=1")
        r = self.client.post(url, {"nome": "Bia", "usuario": "bia", "email": "bia@exemplo.test",
                                   "senha": "Senha-forte-123", "termos": "1", "assinar": "1"})
        self.assertRedirects(r, reverse("prf:planos"))

    def test_gratis_recebe_questoes_de_qualquer_materia_sem_gabarito(self):
        url = reverse("prf:amostra")
        materias = set(Questao.objects.order_by().values_list("i", flat=True).distinct())
        self.assertGreater(len(materias), 5)
        for i in materias:
            itens = self.client.get(url, {"i": i}).json()["itens"]
            self.assertEqual({x["i"] for x in itens}, {i})
            self.assertEqual(len(itens), min(10, Questao.objects.filter(i=i).count()))
            for x in itens:
                self.assertFalse({"g", "why", "tipo", "fi"} & set(x))
        self.assertEqual(cobranca.amostra_usadas(self.u), 0)  # receber não gasta, responder gasta
        r = self.client.post(url, json.dumps({"id": itens[0]["id"]}), content_type="application/json").json()
        q = Questao.objects.get(chave=itens[0]["id"])
        self.assertEqual((r["usadas"], r["questao"]["g"], r["questao"]["why"]), (1, q.g, q.why))

    def test_gratis_so_recebe_o_que_ainda_cabe_no_dia_e_prefere_ineditas(self):
        url = reverse("prf:amostra")
        i = Questao.objects.first().i
        chaves = list(Questao.objects.filter(i=i).values_list("chave", flat=True))
        Estado.objects.create(user=self.u, dados={"qa": {c: {"r": "C"} for c in chaves[3:]}})
        for c in chaves[3:10]:
            self.client.post(url, json.dumps({"id": c}), content_type="application/json")
        itens = self.client.get(url, {"i": i, "n": 50}).json()["itens"]
        self.assertEqual({x["id"] for x in itens}, set(chaves[:3]))
        for c in chaves[:3]:
            self.client.post(url, json.dumps({"id": c}), content_type="application/json")
        self.assertEqual(self.client.get(url).json()["itens"], [])
        r = self.client.post(url, json.dumps({"id": chaves[20]}), content_type="application/json")
        self.assertEqual(r.status_code, 429)
        self.assertNotIn("questao", r.json())  # passou do limite: o gabarito não sai

    def test_sorteio_e_so_para_quem_esta_no_gratis(self):
        url = reverse("prf:amostra")
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 401)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(url).json(), {"ok": True, "ilimitado": True})

    @override_settings(PRF_AMOSTRA_FLASHCARDS="4")
    def test_limite_de_flashcards_configuravel(self):
        self.assertContains(self.client.get(reverse("prf:app")), '"cards": 4')
        Estado.objects.create(user=self.u, dados={"fc": [{"id": "f1"}, {"id": "f2"}]})
        r = self.client.get(reverse("prf:planos"))
        self.assertContains(r, "Até 4")
        self.assertContains(r, "tem 2 flashcards")

    def test_amostra_conta_no_servidor_e_bloqueia_no_limite(self):
        url = reverse("prf:amostra")
        for n in range(10):
            r = self.client.post(url, f'{{"id": "b{n}"}}', content_type="application/json")
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.json()["usadas"], n + 1)
        r = self.client.post(url, '{"id": "b0"}', content_type="application/json")  # repetir a mesma no dia não conta
        self.assertEqual(r.status_code, 200)
        r = self.client.post(url, '{"id": "b99"}', content_type="application/json")
        self.assertEqual(r.status_code, 429)
        self.assertEqual(r.json()["erro"], "limite")
        self.assertEqual(cobranca.amostra_usadas(self.u), 10)

    def test_amostra_zera_no_dia_seguinte(self):
        from .models import UsoAmostra

        ontem = timezone.localdate() - datetime.timedelta(days=1)
        UsoAmostra.objects.create(user=self.u, dia=ontem, itens=[f"b{n}" for n in range(10)])
        self.assertEqual(cobranca.amostra_usadas(self.u), 0)
        r = self.client.post(reverse("prf:amostra"), '{"id": "b1"}', content_type="application/json")
        self.assertEqual(r.status_code, 200)

    @override_settings(PRF_AMOSTRA_QUESTOES="3")
    def test_limite_da_amostra_configuravel(self):
        for n in range(3):
            self.client.post(reverse("prf:amostra"), f'{{"id": "b{n}"}}', content_type="application/json")
        r = self.client.post(reverse("prf:amostra"), '{"id": "b9"}', content_type="application/json")
        self.assertEqual(r.status_code, 429)

    def test_com_plano_nao_tem_limite_nem_amostra(self):
        Assinatura.objects.create(user=self.u, valido_ate=timezone.now() + datetime.timedelta(days=20))
        self.assertNotContains(self.client.get(reverse("prf:app")), "window.PRF_AMOSTRA=")
        r = self.client.post(reverse("prf:amostra"), '{"id": "b1"}', content_type="application/json")
        self.assertTrue(r.json()["ilimitado"])
        self.assertIsNone(self.client.get(reverse("prf:estado")).json()["amostra"])

    def test_admin_nao_ve_amostra(self):
        self.client.force_login(self.admin)
        self.assertNotContains(self.client.get(reverse("prf:app")), "window.PRF_AMOSTRA=")

    @override_settings(PRF_COBRANCA_ATIVA="0")
    def test_cobranca_desligada_nao_tem_amostra(self):
        self.assertNotContains(self.client.get(reverse("prf:app")), "window.PRF_AMOSTRA=")
        self.assertIsNone(self.client.get(reverse("prf:estado")).json()["amostra"])

    def test_sair_volta_para_pagina_inicial(self):
        self.assertRedirects(self.client.get(reverse("prf:sair")), reverse("prf:app"))

    def test_admin_tem_acesso_livre(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("prf:app")).status_code, 200)

    @override_settings(PRF_COBRANCA_ATIVA="0")
    def test_cobranca_desligada_libera_todos(self):
        self.assertEqual(self.client.get(reverse("prf:app")).status_code, 200)

    def test_com_plano_ativo_usa_o_app(self):
        Assinatura.objects.create(user=self.u, valido_ate=timezone.now() + datetime.timedelta(days=20))
        r = self.client.get(reverse("prf:app"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get(reverse("prf:estado")).status_code, 200)

    def test_aviso_de_renovacao_perto_do_fim(self):
        Assinatura.objects.create(user=self.u, valido_ate=timezone.now() + datetime.timedelta(days=3))
        r = self.client.get(reverse("prf:app"))
        self.assertContains(r, "Seu acesso vence em 3 dias")

    def test_plano_vencido_volta_para_a_amostra(self):
        Assinatura.objects.create(user=self.u, valido_ate=timezone.now() - datetime.timedelta(minutes=1))
        self.assertContains(self.client.get(reverse("prf:app")), "window.PRF_AMOSTRA=")
        self.assertEqual(self.client.get(reverse("prf:blog")).status_code, 402)

    @override_settings(PRF_AMOSTRA_QUESTOES="0")
    def test_plano_vencido_bloqueia_sem_amostra(self):
        Assinatura.objects.create(user=self.u, valido_ate=timezone.now() - datetime.timedelta(minutes=1))
        self.assertEqual(self.client.get(reverse("prf:estado")).status_code, 402)

    # ---- processar pagamento
    def test_aprovado_libera_30_dias_uma_vez_so(self):
        self.pedido()
        cobranca.processar(pagamento_mp("111", "ref123"))
        cobranca.processar(pagamento_mp("111", "ref123"))  # aviso repetido não soma de novo
        v = Assinatura.objects.get(user=self.u).valido_ate
        self.assertAlmostEqual((v - timezone.now()).total_seconds(), 30 * 86400, delta=60)
        self.assertEqual(Pagamento.objects.filter(creditado=True).count(), 1)

    def test_renovar_antes_de_vencer_soma_dias(self):
        Assinatura.objects.create(user=self.u, valido_ate=timezone.now() + datetime.timedelta(days=10))
        self.pedido()
        cobranca.processar(pagamento_mp("111", "ref123"))
        v = Assinatura.objects.get(user=self.u).valido_ate
        self.assertAlmostEqual((v - timezone.now()).total_seconds(), 40 * 86400, delta=60)

    def test_pendente_nao_libera(self):
        self.pedido()
        cobranca.processar(pagamento_mp("111", "ref123", status="pending"))
        self.assertFalse(cobranca.tem_acesso(self.u))

    def test_valor_menor_nao_libera(self):
        self.pedido()
        cobranca.processar(pagamento_mp("111", "ref123", valor=1.00))
        self.assertFalse(cobranca.tem_acesso(self.u))

    def test_moeda_diferente_nao_libera(self):
        self.pedido()
        cobranca.processar(pagamento_mp("111", "ref123", moeda="USD"))
        self.assertFalse(cobranca.tem_acesso(self.u))

    def test_reembolso_retira_os_dias(self):
        self.pedido()
        cobranca.processar(pagamento_mp("111", "ref123"))
        self.assertTrue(cobranca.tem_acesso(self.u))
        cobranca.processar(pagamento_mp("111", "ref123", status="refunded"))
        self.assertFalse(cobranca.tem_acesso(self.u))

    def test_referencia_desconhecida_e_ignorada(self):
        self.assertIsNone(cobranca.processar(pagamento_mp("111", "nao-existe")))
        self.assertFalse(Assinatura.objects.exists())

    def test_mesma_preferencia_paga_duas_vezes_vira_dois_registros(self):
        self.pedido()
        cobranca.processar(pagamento_mp("111", "ref123"))
        cobranca.processar(pagamento_mp("222", "ref123"))
        self.assertEqual(Pagamento.objects.filter(creditado=True).count(), 2)
        v = Assinatura.objects.get(user=self.u).valido_ate
        self.assertAlmostEqual((v - timezone.now()).total_seconds(), 60 * 86400, delta=60)

    # ---- webhook
    def chamar_webhook(self, data_id="111", assinatura=None, req_id="req-1"):
        url = reverse("prf:pagamento_webhook") + f"?data.id={data_id}&type=payment"
        return self.client.post(url, data={"type": "payment", "data": {"id": data_id}}, content_type="application/json",
                                HTTP_X_SIGNATURE=assinatura if assinatura is not None else assinar(data_id, req_id),
                                HTTP_X_REQUEST_ID=req_id)

    def test_webhook_assinado_consulta_api_e_libera(self):
        self.pedido()
        with mock.patch.object(cobranca, "consultar_pagamento", return_value=pagamento_mp("111", "ref123")) as m:
            r = self.chamar_webhook()
        self.assertEqual(r.status_code, 200)
        m.assert_called_once_with("111")
        self.assertTrue(cobranca.tem_acesso(self.u))

    def test_webhook_com_assinatura_errada_e_recusado(self):
        self.pedido()
        with mock.patch.object(cobranca, "consultar_pagamento") as m:
            r = self.chamar_webhook(assinatura=assinar("111", "req-1", segredo="outro"))
            r2 = self.chamar_webhook(assinatura="")
            r3 = self.chamar_webhook(assinatura=assinar("999", "req-1"))  # assinatura de outro pagamento
        self.assertEqual((r.status_code, r2.status_code, r3.status_code), (401, 401, 401))
        m.assert_not_called()
        self.assertFalse(cobranca.tem_acesso(self.u))

    def test_webhook_nao_confia_no_corpo(self):
        """Mesmo assinado, o que vale é a consulta na API: se lá está pendente, não libera."""
        self.pedido()
        with mock.patch.object(cobranca, "consultar_pagamento", return_value=pagamento_mp("111", "ref123", status="pending")):
            self.chamar_webhook()
        self.assertFalse(cobranca.tem_acesso(self.u))

    def test_validador_bate_com_exemplo_do_sdk(self):
        self.assertTrue(cobranca.assinatura_valida(assinar("123", "abc"), "abc", "123", SEGREDO))
        self.assertFalse(cobranca.assinatura_valida(assinar("123", "abc"), "abc", "124", SEGREDO))
        self.assertFalse(cobranca.assinatura_valida("lixo", "abc", "123", SEGREDO))

    # ---- checkout, retorno, verificar
    def test_pagar_cria_preferencia_e_redireciona(self):
        resposta = {"id": "pref-1", "init_point": "https://www.mercadopago.com.br/checkout/v1/redirect?pref_id=pref-1"}
        with mock.patch.object(cobranca, "_api", return_value=resposta) as m:
            r = self.client.post(reverse("prf:pagar"))
        self.assertRedirects(r, resposta["init_point"], fetch_redirect_response=False)
        metodo, caminho, corpo = m.call_args[0][:3]
        self.assertEqual((metodo, caminho), ("POST", "/checkout/preferences"))
        self.assertEqual(corpo["items"][0]["unit_price"], 29.90)
        self.assertTrue(corpo["notification_url"].startswith("https://exemplo.test/prf/pagamento/webhook/"))
        p = Pagamento.objects.get()
        self.assertEqual((corpo["external_reference"], p.preferencia, p.user), (p.referencia, "pref-1", self.u))

    def test_retorno_confere_na_api(self):
        self.pedido()
        with mock.patch.object(cobranca, "consultar_pagamento", return_value=pagamento_mp("111", "ref123")):
            r = self.client.get(reverse("prf:pagamento_retorno") + "?payment_id=111&status=approved&external_reference=ref123")
        self.assertRedirects(r, reverse("prf:app"), fetch_redirect_response=False)
        self.assertTrue(cobranca.tem_acesso(self.u))

    def test_retorno_de_pagamento_de_outra_pessoa_nao_libera_para_mim(self):
        outro = User.objects.create_user("beto", "b@exemplo.test", "Senha-forte-123")
        self.pedido(user=outro)
        with mock.patch.object(cobranca, "consultar_pagamento", return_value=pagamento_mp("111", "ref123")):
            self.client.get(reverse("prf:pagamento_retorno") + "?payment_id=111")
        self.assertFalse(cobranca.tem_acesso(self.u))

    def test_botao_verificar(self):
        self.pedido()
        with mock.patch.object(cobranca, "buscar_por_referencia", return_value=[pagamento_mp("111", "ref123")]):
            self.client.post(reverse("prf:pagamento_verificar"))
        self.assertTrue(cobranca.tem_acesso(self.u))

    # ---- admin e cadastro
    def test_admin_libera_e_encerra_manual(self):
        Estado.objects.create(user=self.u)
        self.client.force_login(self.admin)
        self.client.post(reverse("prf:usuarios"), {"acao": "liberar", "id": self.u.pk, "dias": "7"})
        self.assertTrue(cobranca.tem_acesso(self.u))
        self.client.post(reverse("prf:usuarios"), {"acao": "encerrar", "id": self.u.pk})
        self.assertFalse(cobranca.tem_acesso(self.u))
        self.assertEqual(Pagamento.objects.filter(origem="manual", por=self.admin).count(), 2)

    def test_estudante_nao_libera_a_si_mesmo(self):
        self.client.post(reverse("prf:usuarios"), {"acao": "liberar", "id": self.u.pk, "dias": "7"})
        self.assertFalse(cobranca.tem_acesso(self.u))

    def test_cadastro_cria_conta_sem_acesso(self):
        self.client.logout()
        r = self.client.post(reverse("prf:cadastro"), {"nome": "Caio", "usuario": "caio", "email": "caio@exemplo.test",
                                                         "senha": "Senha-forte-123", "termos": "1"})
        self.assertRedirects(r, reverse("prf:app"))  # cai direto na amostra grátis
        caio = User.objects.get(username="caio")
        self.assertFalse(caio.is_staff)
        self.assertTrue(caio.groups.filter(name="PRF assinantes").exists())
        self.assertFalse(cobranca.tem_acesso(caio))

    @override_settings(PRF_CADASTRO_ABERTO="0")
    def test_cadastro_fechado(self):
        self.client.logout()
        self.assertEqual(self.client.get(reverse("prf:cadastro")).status_code, 404)

    def test_paginas_abrem(self):
        Pagamento.objects.create(user=self.u, referencia="r", valor=Decimal("29.90"), dias=30, status="approved",
                                 mp_id="9", creditado=True)
        self.assertContains(self.client.get(reverse("prf:planos")), "R$ 29,90")
        self.assertContains(self.client.get(reverse("prf:termos")), "LGPD")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("prf:usuarios")), "Acesso pago")
        self.client.logout()
        self.assertContains(self.client.get(reverse("prf:entrar")), "Criar conta")
        self.assertContains(self.client.get(reverse("prf:cadastro")), "termos de uso")


CHAVE = "123e4567-e12b-12d1-a456-426655440000"


@override_settings(**{**CONF, "PRF_MP_ATIVO": "0", "PRF_PIX_CHAVE": CHAVE, "PRF_PIX_NOME": "José da Conceição",
                      "PRF_PIX_CIDADE": "João Pessoa"})
class PixTestes(TestCase):
    """Pix direto na chave do dono, com conferência manual (v22)."""

    def setUp(self):
        self.u = User.objects.create_user("ana", password="x", first_name="Ana")
        self.admin = User.objects.create_user("chefe", password="x", is_staff=True)
        self.client.force_login(self.u)

    def avisar(self, nome="Ana Souza"):
        return self.client.post(reverse("prf:pix_avisar"), {"pagador": nome}, follow=True)

    def resolver(self, p, acao="pix_aprovar"):
        self.client.force_login(self.admin)
        return self.client.post(reverse("prf:usuarios"), {"acao": acao, "pagamento": p.pk}, follow=True)

    def test_crc_bate_com_o_valor_de_referencia(self):
        self.assertEqual(cobranca._crc16("123456789"), "29B1")

    def test_copia_e_cola(self):
        self.assertEqual(cobranca.pix_copia_e_cola()[:-4],
                         "00020126580014br.gov.bcb.pix0136" + CHAVE + "5204000053039865405" + "29.90"
                         "5802BR5917JOSE DA CONCEICAO6011JOAO PESSOA62070503***6304")

    def test_formatos_de_chave(self):
        for entrada, esperado in [("123.456.789-09", "12345678909"), ("12.345.678/0001-95", "12345678000195"),
                                  ("+55 (83) 99999-8888", "+5583999998888"), (" Eu@Exemplo.Test ", "eu@exemplo.test"),
                                  (CHAVE.upper(), CHAVE)]:
            with override_settings(PRF_PIX_CHAVE=entrada):
                self.assertEqual(cobranca.pix_chave(), esperado)

    def test_tela_mostra_pix_e_nada_do_mercado_pago(self):
        r = self.client.get(reverse("prf:planos"))
        for t in (CHAVE, cobranca.pix_copia_e_cola(), "<svg", "José da Conceição", "Já paguei"):
            self.assertContains(r, t)
        self.assertNotContains(r, "Mercado Pago")
        self.assertNotContains(r, "cartão")
        self.assertNotContains(self.client.get(reverse("prf:termos")), "Mercado Pago")
        self.client.logout()
        self.assertNotContains(self.client.get(reverse("prf:app")), "Mercado Pago")

    def test_avisar_nao_libera_e_nao_duplica(self):
        self.assertContains(self.avisar(), "em conferência")
        self.avisar()
        self.assertEqual(Pagamento.objects.filter(user=self.u, origem="pix").count(), 1)
        self.assertFalse(cobranca.tem_acesso(self.u))

    def test_aprovar_libera_30_dias_uma_vez_so(self):
        self.avisar()
        p = Pagamento.objects.get()
        self.resolver(p)
        ate = cobranca.validade(self.u)
        self.assertEqual(cobranca.dias_restantes(self.u), 30)
        self.assertContains(self.resolver(p), "já foi resolvido")
        self.assertEqual(cobranca.validade(self.u), ate)
        p.refresh_from_db()
        self.assertEqual((p.status, p.creditado, p.por), ("approved", True, self.admin))

    def test_nao_localizado_nao_libera_e_pode_avisar_de_novo(self):
        self.avisar()
        self.resolver(Pagamento.objects.get(), "pix_recusar")
        self.assertFalse(cobranca.tem_acesso(self.u))
        self.client.force_login(self.u)
        self.assertContains(self.client.get(reverse("prf:planos")), "não localizado")
        self.avisar()
        self.assertEqual(cobranca.pix_pendentes().count(), 1)

    def test_administrador_muda_o_preco_na_tela(self):
        self.client.force_login(self.admin)
        url = reverse("prf:usuarios")
        self.assertContains(self.client.get(url), 'value="29,90"')
        r = self.client.post(url, {"acao": "plano", "preco": "R$ 39,90", "dias": "45"}, follow=True)
        self.assertContains(r, "Plano atualizado: R$ 39,90 por 45 dias.")
        self.assertEqual((cobranca.preco(), cobranca.dias_plano()), (Decimal("39.90"), 45))  # vale mais que a variável
        self.assertIn("540539.90", cobranca.pix_copia_e_cola())
        self.client.force_login(self.u)
        r = self.client.get(reverse("prf:planos"))
        self.assertContains(r, "R$ 39,90")
        self.assertContains(r, "acesso por 45 dias")
        self.assertContains(self.client.get(reverse("prf:app")), '"preco": "39,90"')
        self.client.logout()
        r = self.client.get(reverse("prf:app"))
        self.assertContains(r, "R$ 39,90")
        self.assertNotContains(r, "29,90")

    def test_preco_invalido_nao_salva(self):
        self.client.force_login(self.admin)
        url = reverse("prf:usuarios")
        for preco, dias in (("", "30"), ("abc", "30"), ("-5", "30"), ("0", "30"), ("0,99", "30"), ("29,999", "30"),
                            ("99999", "30"), ("NaN", "30"), ("1e3", "30"), ("29,90", "0"), ("29,90", "x"), ("29,90", "9999")):
            r = self.client.post(url, {"acao": "plano", "preco": preco, "dias": dias}, follow=True)
            self.assertContains(r, "inválido", msg_prefix=f"{preco}/{dias}")
        self.assertIsNone(cobranca.plano_salvo())
        for texto, valor in (("29,9", "29.90"), ("29.90", "29.90"), ("35", "35.00"), ("1.234,56", "1234.56")):
            self.assertEqual(cobranca.ler_preco(texto), Decimal(valor))

    def test_estudante_nao_muda_o_preco(self):
        self.client.force_login(self.u)
        self.client.post(reverse("prf:usuarios"), {"acao": "plano", "preco": "1,00", "dias": "3650"})
        self.assertIsNone(cobranca.plano_salvo())

    def test_preco_mudou_enquanto_a_pessoa_pagava(self):
        token = cobranca.oferta()
        cobranca.salvar_plano(Decimal("49.90"), 60, self.admin)
        p, _ = cobranca.pix_avisar(self.u, "Ana", token)
        self.assertEqual((p.valor, p.dias), (Decimal("29.90"), 30))  # o que o QR code dela mostrava
        p.delete()
        p, _ = cobranca.pix_avisar(self.u, "Ana", token + "x")  # adulterado: vale o preço atual
        self.assertEqual((p.valor, p.dias), (Decimal("49.90"), 60))

    def test_estudante_nao_aprova_o_proprio_pix(self):
        self.avisar()
        self.client.post(reverse("prf:usuarios"), {"acao": "pix_aprovar", "pagamento": Pagamento.objects.get().pk})
        self.assertFalse(cobranca.tem_acesso(self.u))

    def test_administrador_ve_o_aviso_no_app_e_em_usuarios(self):
        self.client.force_login(self.admin)
        antes = b"".join(self.client.get(reverse("prf:app"))).decode()
        self.assertNotIn("para conferir.", antes)
        self.client.force_login(self.u)
        self.avisar("<b>Ana</b>")
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reverse("prf:app")), "1 pagamento Pix para conferir.")
        self.assertContains(self.client.get(reverse("prf:usuarios")), "&lt;b&gt;Ana&lt;/b&gt;")
        self.assertEqual(self.client.post(reverse("prf:usuarios"), {"acao": "pix_aprovar", "pagamento": "x"}).status_code, 302)

    def test_mercado_pago_fica_desligado(self):
        with mock.patch.object(cobranca, "_api") as api:
            self.client.post(reverse("prf:pagar"))
            self.client.post(reverse("prf:pagamento_verificar"))
            self.assertEqual(self.client.post(reverse("prf:pagamento_webhook")).status_code, 503)
        api.assert_not_called()
        with override_settings(PRF_PIX_CHAVE=""):  # só ter o token antigo não liga o Mercado Pago
            self.assertEqual(cobranca.forma(), "")
            self.assertContains(self.client.get(reverse("prf:planos")), "ainda não foi configurado")
            self.avisar()
            self.assertFalse(Pagamento.objects.exists())


class EstadoTestes(TestCase):
    """Salvamento dos dados de estudo (v20)."""

    def setUp(self):
        self.u = User.objects.create_user("ana", "ana@exemplo.test", "Senha-forte-123")
        self.client.force_login(self.u)
        self.url = reverse("prf:estado")

    def put(self, dados, comprimir=True, url=None, **h):
        corpo = json.dumps(dados).encode()
        return self.client.put(url or self.url, gzip.compress(corpo) if comprimir else corpo,
                               content_type="application/octet-stream", headers=h)

    def salvo(self):
        return Estado.objects.get(user=self.u).dados

    def test_dados_maiores_que_o_limite_padrao_do_django(self):
        grande = {"myq": [{"id": str(n), "q": os.urandom(500).hex()} for n in range(6000)]}
        for comprimir in (True, False):  # comprimido e do jeito antigo
            Estado.objects.all().delete()
            self.assertEqual(self.put(grande, comprimir).status_code, 200)
            self.assertEqual(len(self.salvo()["myq"]), 6000)

    def test_envio_em_partes(self):
        corpo = gzip.compress(json.dumps({"logs": [{"id": 1}]}).encode())
        up, meio = "a" * 32, len(corpo) // 2
        with tempfile.TemporaryDirectory() as pasta, mock.patch.object(
                Midia._meta.get_field("arquivo"), "storage", FileSystemStorage(location=pasta)):
            url = f"{self.url}?up={up}&total={len(corpo)}&inicio="
            tipo = "application/octet-stream"
            self.assertEqual(self.client.put(url + "0", corpo[:meio], content_type=tipo).status_code, 202)
            self.assertEqual(self.client.put(url + "0", corpo[:meio], content_type=tipo).status_code, 202)  # recomeça
            self.assertEqual(self.client.put(url + "3", corpo[meio:], content_type=tipo).status_code, 400)
            self.assertEqual(self.client.put(url + str(meio), corpo[meio:], content_type=tipo).status_code, 200)
        self.assertEqual(self.salvo(), {"logs": [{"id": 1}]})

    def test_estado_vazio_nao_apaga_o_que_existe(self):
        self.put({"logs": [{"id": 1}]})
        r = self.put({"cfg": {"metaH": 15}, "logs": [], "qa": {}})
        self.assertEqual((r.status_code, r.json()["dados"]), (409, {"logs": [{"id": 1}]}))
        self.assertEqual(self.put({"logs": []}, **{"X-PRF-Zerar": "1"}).status_code, 200)  # Zerar progresso
        self.assertEqual(self.salvo(), {"logs": []})

    def test_outro_aparelho_salvou_antes(self):
        base = self.put({"logs": [{"id": 1}]}).json()["atualizado"]
        self.assertEqual(self.client.get(self.url).json()["atualizado"], base)
        self.assertEqual(self.put({"logs": [{"id": 1}, {"id": 2}]}, **{"X-PRF-Base": base}).status_code, 200)
        r = self.put({"logs": [{"id": 3}]}, **{"X-PRF-Base": base})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(len(self.salvo()["logs"]), 2)

    def test_outra_conta_na_mesma_sessao_e_corpo_estragado(self):
        self.assertEqual(self.put({"logs": [{"id": 1}]}, **{"X-PRF-Usuario": "bia"}).status_code, 401)
        self.assertEqual(self.put({"logs": [{"id": 1}]}, **{"X-PRF-Usuario": "ana"}).status_code, 200)
        ruim = gzip.compress(b'{"logs":[]}')[:-9]
        self.assertEqual(self.client.put(self.url, ruim, content_type="application/octet-stream").status_code, 400)
        self.assertEqual(self.salvo(), {"logs": [{"id": 1}]})


class BancoTestes(TestCase):
    """Banco de questões único (v21): todos veem, só administradores escrevem."""

    def setUp(self):
        self.u = User.objects.create_user("ana", "ana@exemplo.test", "Senha-forte-123")
        self.admin = User.objects.create_user("chefe", "c@exemplo.test", "Senha-forte-123", is_staff=True)
        self.url = reverse("prf:questoes")

    def post(self, **d):
        return self.client.post(self.url, json.dumps(d), content_type="application/json")

    def test_migracao_deixou_tudo_no_banco_sem_repetir(self):
        n = Questao.objects.count()
        self.assertGreater(n, 6600)
        self.assertEqual(len({banco.norm(q) for q in Questao.objects.values_list("q", flat=True)}), n)
        self.assertTrue(Questao.objects.filter(chave="b0").exists())  # ids antigos das questões fixas

    def test_todos_veem_o_mesmo_banco(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        vistos = []
        for quem in (self.u, self.admin):
            self.client.force_login(quem)
            d = self.client.get(self.url).json()
            vistos.append(({q["id"] for q in d["itens"]}, len(d["itens"])))
            self.assertEqual(self.client.get(self.url, {"v": d["v"]}).json(), {"igual": True})
        self.assertEqual(vistos[0], vistos[1])
        self.assertEqual(vistos[0][1], Questao.objects.count())
        r = self.client.get(self.url, headers={"Accept-Encoding": "gzip"})
        self.assertEqual(len(json.loads(gzip.decompress(r.content))["itens"]), vistos[0][1])

    @override_settings(**CONF)
    def test_sem_plano_nao_baixa_o_banco(self):
        self.client.force_login(self.u)
        self.assertEqual(self.client.get(self.url).status_code, 402)

    def test_so_administrador_escreve(self):
        x = Lote.objects.first()
        n = Questao.objects.count()
        urls = [reverse("prf:lote", args=[x.pk]), reverse("prf:questao", args=["b0"])]
        for entrar, cod in ((False, 401), (True, 403)):
            if entrar:
                self.client.force_login(self.u)
            self.assertEqual(self.post(nome="X", itens=[{"q": "Nova", "g": "C"}]).status_code, cod)
            for url in urls:
                self.assertEqual(self.client.delete(url).status_code, cod)
            self.assertEqual(self.client.put(urls[0], "{}", content_type="application/json").status_code, cod)
        self.assertEqual(Questao.objects.count(), n)

    def test_importar_atualiza_sem_duplicar_e_mantem_o_id(self):
        self.client.force_login(self.admin)
        antes = self.client.get(self.url).json()["v"]
        r = self.post(nome="Lote T", i=7, j=1, origem="prova", itens=[
            {"q": "Questão de teste número um.", "g": "C", "why": "a"}, {"q": "questao de TESTE numero um", "g": "C"},
            {"q": "Questão de teste número dois.", "g": "E", "i": 8, "j": 2}, {"q": "", "g": "C"}, {"q": "Sem gabarito"}])
        j = r.json()
        self.assertEqual((j["novos"], j["repetidos"], j["invalidos"]), (2, 1, 2))
        q = Questao.objects.get(marca=banco.marca("Questão de teste número um."))
        r = self.post(nome="lote t", itens=[{"q": "Questão de teste número um.", "g": "E", "why": ""}]).json()
        self.assertEqual((r["novos"], r["atualizados"], r["lote"]), (0, 1, j["lote"]))
        novo = Questao.objects.get(pk=q.pk)
        self.assertEqual((novo.chave, novo.g, novo.why, novo.origem), (q.chave, "E", "a", "prova"))
        self.assertNotEqual(self.client.get(self.url).json()["v"], antes)
        url = reverse("prf:lote", args=[j["lote"]])
        self.assertEqual(self.client.put(url, '{"origem": "professor"}', content_type="application/json").status_code, 200)
        self.assertEqual(self.client.put(url, '{"origem": "x"}', content_type="application/json").status_code, 400)
        self.assertEqual(self.client.delete(url).status_code, 200)
        self.assertFalse(Questao.objects.filter(pk=q.pk).exists())
        self.post(nome="Lote T", itens=[{"q": "Questão de teste número um.", "g": "C"}])
        self.assertTrue(Questao.objects.filter(chave=q.chave).exists())  # importou de novo: mesmo id, progresso volta
        for ruim in ({}, {"itens": []}, {"itens": "x"}):
            self.assertEqual(self.post(**ruim).status_code, 400)

    def test_junta_o_que_o_administrador_tinha_so_na_conta(self):
        n = Questao.objects.count()
        ja = Questao.objects.get(chave="b0")
        dados = {"lotes": [{"id": 5, "nome": "Meu lote", "i": 3, "j": 0, "fonte": "PDF", "origem": "prova"}],
                 "myq": [{"id": "L5-0", "lote": 5, "i": 3, "j": 0, "q": "Item só da conta do chefe.", "g": "C"},
                         {"id": "L5-1", "lote": 5, "i": 3, "j": 0, "q": ja.q, "g": "E" if ja.g == "C" else "C"},
                         {"id": "u99", "i": 2, "j": 1, "q": "Item escrito à mão pelo chefe.", "g": "E"}]}
        self.assertEqual(banco.juntar_de_estado(Questao, Lote, dados, self.admin), 2)
        self.assertEqual(Questao.objects.count(), n + 2)
        ja.refresh_from_db()
        self.assertNotEqual(ja.g, dados["myq"][1]["g"])  # o que já está no banco não é trocado
        x = Questao.objects.get(q="Item escrito à mão pelo chefe.")
        self.assertEqual((x.origem, x.lote.nome, x.chave), ("equipe", banco.AVULSAS, banco.chave(x.q)))
        self.assertEqual(banco.juntar_de_estado(Questao, Lote, None), 0)

    # ---- fontes só para administradores (v31)
    def _lote_de_prova(self):
        self.client.force_login(self.admin)
        self.post(nome="Lote do Prof. Fulano", i=7, j=1, origem="prova", fonte="Cursinho Tal, Aula 06", itens=[
            {"q": "Item de prova do teste.", "g": "C", "fi": "Prova Tal, comentada pelo prof. Fulano"},
            {"q": "Item autoral do teste.", "g": "E", "origem": "autoral", "fi": "Criada por IA com base na Aula 06"}])

    def test_fonte_e_lote_so_para_administrador(self):
        self._lote_de_prova()
        adm = self.client.get(self.url)
        d = {q["q"]: q for q in adm.json()["itens"]}
        self.assertIn("Fulano", d["Item de prova do teste."]["fi"])
        self.assertTrue(adm.json()["lotes"])
        self.client.force_login(self.u)
        r = self.client.get(self.url, {"v": adm.json()["v"]})  # cópia de administrador no mesmo navegador é trocada
        j = r.json()
        self.assertEqual(j["lotes"], [])
        for q in j["itens"]:
            self.assertFalse({"fi", "fonte", "lote"} & set(q))
            self.assertIn(q.get("origem", ""), ("", "autoral"))
        d = {q["q"]: q for q in j["itens"]}
        self.assertNotIn("origem", d["Item de prova do teste."])  # o que não é nosso não é chamado de autoral
        self.assertEqual(d["Item autoral do teste."]["origem"], "autoral")
        for nome in ("Fulano", "Cursinho Tal", "Criada por IA"):
            self.assertNotIn(nome, r.content.decode())
        self.assertEqual(self.client.get(self.url, {"v": j["v"]}).json(), {"igual": True})
        self.client.force_login(self.admin)
        self.assertTrue(self.client.get(self.url, {"v": j["v"]}).json()["lotes"])

    def test_ia_vira_autoral(self):
        self._lote_de_prova()
        self.assertEqual(Questao.objects.get(q="Item autoral do teste.").fi, "Autoral, com base na Aula 06")
        self.assertEqual(banco.autoral("3 autorais criados por IA com base na aula."), "3 autorais com base na aula.")
        self.assertEqual(banco.autoral("texto da UNESCO sobre IA"), "texto da UNESCO sobre IA")
        for campo in ("fi", "fonte"):
            self.assertFalse(Questao.objects.filter(**{campo + "__iregex": r"criad[oa]s? por (ia|claude)"}).exists())
        self.assertFalse(Lote.objects.filter(fonte__iregex=r"criad[oa]s? por (ia|claude)").exists())
        self.assertNotIn("claude", (Path(__file__).resolve().parent / "app/index.html").read_text(encoding="utf-8").lower())

    def test_migracao_limpa_o_que_ja_estava_gravado(self):
        q = Questao.objects.get(chave="b0")
        Questao.objects.filter(pk=q.pk).update(fi="Criada por IA com base na lei seca")
        antes, resto = banco.versao(), Questao.objects.exclude(pk=q.pk).values_list("pk", "atualizado")[:5]
        resto = list(resto)
        import_module("prf.migrations.0009_fontes_autorais").limpar(apps, None)
        self.assertEqual(Questao.objects.get(pk=q.pk).fi, "Autoral, com base na lei seca")
        self.assertEqual(list(Questao.objects.exclude(pk=q.pk).values_list("pk", "atualizado")[:5]), resto)
        self.assertNotEqual(banco.versao(), antes)

    @override_settings(**CONF)
    def test_plano_gratis_nao_recebe_a_fonte(self):
        self._lote_de_prova()
        Questao.objects.exclude(q__in=["Item de prova do teste.", "Item autoral do teste."]).delete()
        self.client.force_login(self.u)
        url = reverse("prf:amostra")
        itens = {q["q"]: q for q in self.client.get(url).json()["itens"]}
        self.assertEqual({k: q["origem"] for k, q in itens.items()},
                         {"Item de prova do teste.": "", "Item autoral do teste.": "autoral"})
        for q in itens.values():
            self.assertFalse({"fi", "fonte", "lote"} & set(q))
            r = self.client.post(url, json.dumps({"id": q["id"]}), content_type="application/json").json()
            self.assertEqual(set(r["questao"]), {"g", "why", "tipo"})


@override_settings(**{**CONF, "PRF_MP_ATIVO": "0", "PRF_PIX_CHAVE": CHAVE})
class UsuariosTestes(TestCase):
    """Tela de usuários (v27): só pessoas do Pró PRF, conferido no servidor."""

    def setUp(self):
        self.dono = User.objects.create_superuser("kleber", "k@exemplo.test", "Senha-forte-123")
        self.chefe = User.objects.create_user("chefe", password="Senha-forte-123", is_staff=True)
        self.fora = User.objects.create_user("loja-dois", "loja@exemplo.test", "Senha-forte-123")
        self.fora_staff = User.objects.create_user("gerente-loja", password="Senha-forte-123", is_staff=True)
        self.url = reverse("prf:usuarios")
        self.client.force_login(self.dono)

    def nomes(self):
        return {u.username for u in self.client.get(self.url).context["lista"]}

    def filtros(self):
        return {f: n for f, _, n in self.client.get(self.url).context["filtros"]}

    def pessoa(self, nome, dias=None):
        u = User.objects.create_user(nome, password="Senha-forte-123")
        Estado.objects.create(user=u)
        if dias is not None:
            Assinatura.objects.create(user=u, valido_ate=timezone.now() + datetime.timedelta(days=dias))
        return u

    def test_lista_so_quem_e_do_prf(self):
        self.assertEqual(self.nomes(), {"kleber"})  # quem está logado sempre se vê
        seguranca.entrar_no_grupo(User.objects.create_user("no-grupo"))
        Estado.objects.create(user=self.chefe)
        cobranca.amostra_registrar(User.objects.create_user("usou-gratis"), "b1")
        cobranca.pix_avisar(User.objects.create_user("avisou-pix"))
        self.assertEqual(self.nomes(), {"kleber", "no-grupo", "chefe", "usou-gratis", "avisou-pix"})
        self.assertNotContains(self.client.get(self.url), "loja")

    def test_conta_de_outro_sistema_nao_muda_nem_mandando_o_numero_dela(self):
        for alvo in (self.fora, self.fora_staff):
            for acao in ("senha", "liberar", "encerrar", "ativo"):
                r = self.client.post(self.url, {"acao": acao, "id": alvo.pk, "senha": "Outra-senha-456", "dias": "5"})
                self.assertEqual(r.status_code, 404, acao)
            alvo.refresh_from_db()
            self.assertTrue(alvo.is_active and alvo.check_password("Senha-forte-123"))
        self.assertFalse(Assinatura.objects.exists() or Pagamento.objects.exists())
        for ruim in ("", "x", "999999"):
            self.assertEqual(self.client.post(self.url, {"acao": "ativo", "id": ruim}).status_code, 404)

    def test_acoes_valem_para_quem_e_do_prf(self):
        ana = self.pessoa("ana")
        self.client.post(self.url, {"acao": "senha", "id": ana.pk, "senha": "Outra-senha-456"})
        self.client.post(self.url, {"acao": "ativo", "id": ana.pk})
        ana.refresh_from_db()
        self.assertTrue(ana.check_password("Outra-senha-456"))
        self.assertFalse(ana.is_active)
        self.assertIn("ana", self.nomes())  # desativada continua na lista, para poder reativar

    def test_criar_pela_tela_entra_no_grupo_e_na_lista(self):
        self.client.post(self.url, {"acao": "criar", "nome": "Maria", "usuario": "maria", "senha": "Senha-forte-123"})
        self.assertTrue(User.objects.get(username="maria").groups.filter(name=seguranca.GRUPO).exists())
        self.assertIn("maria", self.nomes())
        r = self.client.post(self.url, {"acao": "criar", "usuario": "loja-dois", "senha": "Senha-forte-123"}, follow=True)
        self.assertContains(r, "outro sistema do site")

    def test_incluir_conta_que_ja_existia_sem_prender_no_prf(self):
        self.client.post(self.url, {"acao": "incluir", "usuario": "LOJA@exemplo.test"})
        self.assertIn("loja-dois", self.nomes())
        self.assertFalse(self.fora.groups.exists())
        self.assertFalse(cobranca.tem_acesso(self.fora))
        self.assertContains(self.client.post(self.url, {"acao": "incluir", "usuario": "ninguem"}, follow=True), "Não achei")
        self.client.force_login(self.chefe)  # administrador comum não puxa conta de outro sistema
        self.client.post(self.url, {"acao": "incluir", "usuario": "gerente-loja"})
        self.assertNotIn("gerente-loja", self.nomes())

    def test_administrador_comum_nao_mexe_no_principal(self):
        Estado.objects.create(user=self.dono)
        self.client.force_login(self.chefe)
        for acao in ("senha", "ativo"):
            self.client.post(self.url, {"acao": acao, "id": self.dono.pk, "senha": "Outra-senha-456"})
        self.dono.refresh_from_db()
        self.assertTrue(self.dono.is_active and self.dono.check_password("Senha-forte-123"))

    def test_resumo_e_filtros(self):
        self.pessoa("paga", 10)
        self.pessoa("venceu", -3)
        cobranca.pix_avisar(self.pessoa("gratis"))
        self.assertEqual(self.filtros(), {"todos": 4, "pagante": 1, "gratis": 1, "pix": 1, "vencido": 1})
        r = self.client.get(self.url)
        self.assertEqual(r.context["lista"][0].username, "gratis")  # quem espera aprovação vem primeiro
        self.assertContains(r, "(10 dias)")
        with override_settings(PRF_COBRANCA_ATIVA="0"):
            self.assertEqual(self.filtros(), {"todos": 4})

    def test_volta_para_a_mesma_busca(self):
        ana = self.pessoa("ana")
        r = self.client.post(self.url + "?q=ana+b&f=gratis&next=//x", {"acao": "liberar", "id": ana.pk, "dias": "3"})
        self.assertEqual(r["Location"], self.url + "?q=ana+b&f=gratis")


class NomeEAvisoTestes(TestCase):
    AVISO = "Plataforma independente de estudos. Não tem vínculo com a Polícia Rodoviária Federal nem com o Cebraspe."

    def confere(self, nome):
        r = self.client.get(reverse(nome))
        self.assertEqual(r.status_code, 200, nome)
        html = r.getvalue().decode()
        self.assertEqual(html.count(self.AVISO), 1, nome)
        self.assertIn("Pró PRF", html, nome)
        self.assertNotIn("PRF 2027", html, nome)
        self.assertNotIn("PRF <i>2027", html, nome)

    @override_settings(**CONF)
    def test_nome_novo_e_aviso_em_todas_as_paginas(self):
        for nome in ("prf:app", "prf:entrar", "prf:cadastro", "prf:termos"):
            self.confere(nome)
        self.client.force_login(User.objects.create_user("chefe", "c@exemplo.test", "Senha-forte-123", is_staff=True))
        for nome in ("prf:app", "prf:planos", "prf:usuarios"):
            self.confere(nome)

    @override_settings(PRF_PIX_CHAVE="chave@exemplo.test", PRF_PIX_NOME="", PRF_PLANO_NOME="")
    def test_nome_no_pix_e_no_plano(self):
        self.assertIn("5907PRO PRF", cobranca.pix_copia_e_cola())
        self.assertTrue(cobranca.nome_plano().startswith("Pró PRF"))


class CoresTestes(TestCase):
    """v28: o app inteiro usa a paleta azul e amarela."""
    APP = Path(__file__).resolve().parent / "app"

    def test_paleta_azul_e_amarela(self):
        html = (self.APP / "index.html").read_text(encoding="utf-8")
        for cor in ("#0B2A5B", "#134E9B", "#FFC107", "#F4F6FA"):
            self.assertIn(cor, html)
        for antiga in ("#c96442", "#d97757", "#f5f2ea", "#fbf8f1", "#1f1e1c"):
            self.assertNotIn(antiga, html.lower())

    def test_todas_as_variaveis_de_cor_existem_nos_dois_temas(self):
        html = (self.APP / "index.html").read_text(encoding="utf-8")
        claro = html.split(":root{", 1)[1].split("}", 1)[0]
        escuro = html.split(":root[data-tema=escuro]{", 1)[1].split("}", 1)[0]
        auto = html.split(":root:not([data-tema=claro]){", 1)[1].split("}", 1)[0]
        self.assertEqual(escuro, auto)
        nomes = lambda bloco: set(re.findall(r"(--[a-z0-9-]+):", bloco))
        self.assertEqual(nomes(claro) - {"--serif"}, nomes(escuro))
        self.assertTrue({f"--m{i}" for i in range(14)} <= nomes(claro))

    def test_barra_do_celular_e_cache(self):
        self.assertIn('"theme_color": "#0B2A5B"', (self.APP / "manifest.json").read_text(encoding="utf-8"))
        self.assertIn("pro-prf-v32", (self.APP / "sw.js").read_text(encoding="utf-8"))


class DuvidasTestes(TestCase):
    """v32: página Dúvidas. A busca roda no aparelho; aqui se confere o conteúdo e as ligações com o app."""
    HTML = (Path(__file__).resolve().parent / "app" / "index.html").read_text(encoding="utf-8")

    def setUp(self):
        self.bloco = self.HTML.split("v32: Dúvidas", 1)[1].split("const PAGES=", 1)[0]
        self.temas = re.findall(r"^ \{g:'(\w+)'.*$", self.bloco, re.M)
        self.linhas = re.findall(r"^ \{g:'\w+',.*?(?=^ \{g:|^ // ----|^\];)", self.bloco, re.M | re.S)

    def test_esta_no_menu_no_inicio_e_no_plano_gratis(self):
        self.assertIn("duvidas:'Dúvidas'", self.HTML)
        self.assertIn("['duvidas','duvida','Dúvidas']", self.HTML)
        self.assertIn("['duvidas','duvida','#0B2A5B','Dúvidas'", self.HTML)
        self.assertIn("duvidas:pDuvidas", self.HTML)
        self.assertIn("if(p==='inicio'||p==='duvidas')return true;", self.HTML)

    def test_todo_grupo_tem_tema_e_todo_tema_tem_grupo(self):
        grupos = re.findall(r"\['(\w+)','\w+','[^']+'\]", self.bloco.split("const DUVG=", 1)[1].split("\n", 1)[0])
        self.assertEqual(len(grupos), 14)
        self.assertEqual(set(grupos), set(self.temas))
        self.assertEqual(len(self.linhas), len(self.temas))

    def test_botoes_levam_a_telas_que_existem(self):
        telas = set(re.findall(r"(\w+):'", self.HTML.split("const PAGES={", 1)[1].split("};", 1)[0])) | {"menu"}
        destinos = re.findall(r"\['[^']+','(\w+)'(?:,\{[^}]*\})?\]", "".join(self.linhas))
        self.assertGreater(len(destinos), 50)
        self.assertLessEqual(set(destinos), telas)
        self.assertEqual(set(re.findall(r"link:\['[^']+','([^']+)'\]", self.bloco)), {"planos/", "termos/"})

    def test_nao_cita_ia(self):
        self.assertNotRegex(self.bloco, r"(?i)claude|intelig\S+ artificial|chatgpt|\bIA\b")


class AnalyticsTestes(TestCase):
    """v29/v30: Google só com PRF_GTM_ID ou PRF_GA_ID válido, e nunca na tela de usuários."""
    GTAG = "googletagmanager.com/gtag/js?id=G-ABC123DEF4"

    def html(self, nome):
        r = self.client.get(reverse(nome))
        self.assertEqual(r.status_code, 200, nome)
        return r.getvalue().decode()

    def paginas(self):
        for nome in ("prf:app", "prf:entrar", "prf:cadastro", "prf:termos"):
            yield nome, self.html(nome)
        aluno = User.objects.create_user("ana", "ana@exemplo.test", "Senha-forte-123")
        self.client.force_login(aluno)  # plano grátis
        yield "app grátis", self.html("prf:app")
        yield "prf:planos", self.html("prf:planos")
        cobranca.liberar_manual(aluno, 3, aluno)  # com o aviso de renovar
        yield "app vencendo", self.html("prf:app")
        cobranca.liberar_manual(aluno, 60, aluno)
        yield "app completo", self.html("prf:app")

    @override_settings(**CONF, PRF_GA_ID=" g-abc123def4 ")
    def test_com_id_aparece_uma_vez_em_cada_pagina(self):
        for nome, html in self.paginas():
            self.assertEqual(html.count(self.GTAG), 1, nome)
            self.assertLess(html.index(self.GTAG), html.index("</head>"), nome)

    @override_settings(**CONF, PRF_GA_ID="")
    def test_sem_id_nada_do_google(self):
        for nome, html in self.paginas():
            self.assertNotIn("googletagmanager", html, nome)
            self.assertNotIn("Google Analytics", html, nome)

    @override_settings(**CONF)
    def test_id_errado_e_ignorado(self):
        for errado in ("UA-12345-1", "G-", "G-XXXX';alert(1)//", "12345678"):
            with override_settings(PRF_GA_ID=errado):
                self.assertNotIn("googletagmanager", self.html("prf:entrar"), errado)

    @override_settings(**CONF, PRF_GA_ID="G-ABC123DEF4")
    def test_tela_de_usuarios_fica_de_fora_e_termos_avisam(self):
        self.assertIn("Cookies de análise (Google Analytics)", self.html("prf:termos"))
        self.client.force_login(User.objects.create_user("chefe", "c@exemplo.test", "Senha-forte-123", is_staff=True))
        html = self.html("prf:usuarios")
        self.assertNotIn("googletagmanager", html)
        self.assertIn('<meta name="referrer" content="strict-origin">', html)

    @override_settings(**CONF, PRF_GTM_ID="gtm-abc1234 ", PRF_GA_ID="G-ABC123DEF4")
    def test_gtm_tem_prioridade_e_nao_conta_em_dobro(self):
        for nome, html in self.paginas():
            self.assertEqual(html.count("googletagmanager.com/gtm.js?id=GTM-ABC1234"), 1, nome)
            self.assertNotIn("gtag/js", html, nome)
            self.assertNotIn("G-ABC123DEF4", html, nome)
            self.assertLess(html.index("gtag('consent','default'"), html.index("'gtm.start'"), nome)
            self.assertRegex(html, r'<body><noscript><iframe src="https://www.googletagmanager.com/ns.html\?id=GTM-ABC1234"')
        self.assertIn("Cookies de análise (Google Analytics)", self.html("prf:termos"))
        self.client.force_login(User.objects.create_user("chefe", "c@exemplo.test", "Senha-forte-123", is_staff=True))
        self.assertNotIn("googletagmanager", self.html("prf:usuarios"))

    @override_settings(**CONF, PRF_GA_ID="")
    def test_gtm_errado_e_ignorado(self):
        for errado in ("GTM-", "G-ABC123DEF4", "GTM-X1');alert(1)//", "53HTKVCM"):
            with override_settings(PRF_GTM_ID=errado):
                self.assertNotIn("googletagmanager", self.html("prf:entrar"), errado)
