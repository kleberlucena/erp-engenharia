"""Testes da cobrança e do salvamento. Nenhum teste fala com o Mercado Pago de verdade: a API é simulada.
Rodar: python manage.py test prf
"""
import datetime
import gzip
import hashlib
import hmac
import json
import os
import tempfile
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.core.files.storage import FileSystemStorage
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import banco, cobranca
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
        self.assertNotContains(r, "Criar conta grátis")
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
        self.assertContains(r, "Amostra grátis: crimes de trânsito")
        j = self.client.get(reverse("prf:estado")).json()  # o progresso da amostra fica salvo
        self.assertEqual(j["amostra"], {"limite": 10, "usadas": 0})
        r = self.client.put(reverse("prf:estado"), '{"qa": {}}', content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get(reverse("prf:blog")).status_code, 402)  # blog é do plano completo
        self.assertContains(self.client.get(reverse("prf:planos")), "você usou 0 de 10 questões hoje")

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
        amostra = json.loads((banco.INICIAL.parent.parent / "amostra" / "questoes.json").read_text(encoding="utf-8"))
        for it in amostra["itens"]:
            self.assertTrue(Questao.objects.filter(chave=banco.chave(it["q"])).exists())

    def test_todos_veem_o_mesmo_banco(self):
        self.assertEqual(self.client.get(self.url).status_code, 401)
        vistos = []
        for quem in (self.u, self.admin):
            self.client.force_login(quem)
            d = self.client.get(self.url).json()
            vistos.append((d["v"], len(d["itens"])))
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
