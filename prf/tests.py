"""Testes da cobrança. Nenhum teste fala com o Mercado Pago de verdade: a API é simulada.
Rodar: python manage.py test prf
"""
import datetime
import hashlib
import hmac
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from . import cobranca
from .models import Assinatura, Pagamento

User = get_user_model()
SEGREDO = "segredo-de-teste"
CONF = dict(PRF_COBRANCA_ATIVA="1", PRF_MP_ACCESS_TOKEN="TEST-token-falso", PRF_MP_WEBHOOK_SECRET=SEGREDO,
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

    @override_settings(PRF_COBRANCA_ATIVA="0")
    def test_cobranca_desligada_visitante_vai_para_o_login_como_antes(self):
        self.client.logout()
        r = self.client.get(reverse("prf:app"))
        self.assertRedirects(r, reverse("prf:entrar") + "?next=" + reverse("prf:app"), fetch_redirect_response=False)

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
