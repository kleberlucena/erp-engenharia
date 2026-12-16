# Cobrança do PRF 2027 (Mercado Pago, R$ 29,90 por 30 dias)

## Como funciona
- A pessoa cria a conta (ou você cria em /prf/usuarios/), entra e cai na tela **Planos**.
- Ela clica em **Pagar R$ 29,90** e vai para a página do Mercado Pago (Pix ou cartão).
- Quando o pagamento é aprovado, o Mercado Pago avisa o site (webhook). O site confere o pagamento direto na API do Mercado Pago e libera **30 dias**. Renovar antes de vencer soma os dias.
- Ao voltar do Mercado Pago o site também confere. Se o aviso atrasar, existe o botão **"Já paguei, verificar"**.
- Venceu: o app bloqueia e manda para Planos. Os dados de estudo continuam guardados. Faltando 5 dias ou menos, aparece um aviso "Renovar" dentro do app.
- Reembolso ou estorno: os 30 dias daquele pagamento são retirados sozinhos.
- Administradores (staff) sempre têm acesso. Em /prf/usuarios/ aparece a coluna **Acesso pago**, com os botões **+ dias** (liberar na mão) e **Encerrar**. Tudo fica registrado em Admin > Pagamentos.
- Enquanto `PRF_COBRANCA_ATIVA` não for `1`, **nada muda**: todos os usuários logados continuam usando o app como hoje.

## 1. Instalar a versão 18
1. Substitua a pasta `~/django-site/prf/` pela do zip.
2. `python manage.py migrate` (cria as tabelas de acesso pago e de pagamentos).
3. Opcional: `python manage.py test prf` (27 testes, nenhum fala com o Mercado Pago de verdade).

## 2. Pegar as credenciais de TESTE no Mercado Pago
1. Entre em https://www.mercadopago.com.br/developers com a sua conta e abra **Suas integrações**.
2. **Criar aplicação**: escolha pagamentos online e o produto **Checkout Pro**.
3. Na aplicação, abra **Credenciais de teste** e copie o **Access Token** (começa com `TEST-` ou `APP_USR-`).
   Se o painel pedir, crie em **Contas de teste** uma conta *vendedor* e uma *comprador*. Use as credenciais da conta vendedora e pague com a compradora.
4. Em **Webhooks > Configurar notificações**, na aba **Modo de teste**:
   - URL: `https://SEU-ENDERECO/prf/pagamento/webhook/` (o endereço do passo 4 abaixo)
   - Evento: **Pagamentos**
   - Salve e copie a **assinatura secreta**.
Nunca mande esses códigos por chat nem coloque no código. Eles vão só em variáveis de ambiente no seu computador ou servidor.

## 3. Variáveis de ambiente (no seu computador)
Crie o arquivo `~/django-site/.env-prf` (fora de qualquer pasta que vá para o GitHub):
```
export PRF_COBRANCA_ATIVA=1
export PRF_MP_ACCESS_TOKEN='cole-aqui-o-access-token-de-teste'
export PRF_MP_WEBHOOK_SECRET='cole-aqui-a-assinatura-secreta'
export PRF_SITE_URL='https://SEU-ENDERECO'
export PRF_CADASTRO_ABERTO=1
# opcionais: PRF_PLANO_PRECO=29.90  PRF_PLANO_DIAS=30  PRF_PLANO_NOME='PRF 2027 - 30 dias'
```
Antes de rodar o servidor: `source ~/django-site/.env-prf`.

## 4. Testar no seu computador com um túnel (endereço https temporário)
O Mercado Pago só consegue avisar o site se ele tiver um endereço público com https.
1. Instale o cloudflared (https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/).
2. Com o Django rodando em 127.0.0.1:8001, rode: `cloudflared tunnel --url http://127.0.0.1:8001`
3. Ele mostra um endereço como `https://algo-aleatorio.trycloudflare.com`. Use esse endereço em `PRF_SITE_URL` e na URL do webhook (passo 2.4).
4. Em `config/settings.py`, libere o endereço:
   ```
   ALLOWED_HOSTS += [".trycloudflare.com"]
   CSRF_TRUSTED_ORIGINS = ["https://*.trycloudflare.com"]
   ```
5. `source ~/django-site/.env-prf` e reinicie o `runserver`.
O endereço do túnel muda a cada vez que você o abre: atualize `PRF_SITE_URL` e a URL do webhook.

## 5. Roteiro de teste (tudo em modo de teste, sem dinheiro real)
1. Numa janela anônima, abra `https://SEU-ENDERECO/prf/cadastro/` e crie uma conta de aluno. Ela deve cair em Planos, com "Sem acesso".
2. Tente abrir `/prf/`: deve voltar para Planos.
3. Clique em **Pagar R$ 29,90** e pague com a conta compradora de teste ou com um cartão de teste do Mercado Pago (veja "Cartões de teste" na documentação; o nome do titular `APRO` aprova o pagamento).
4. Ao voltar, o acesso deve estar liberado por 30 dias. Em Admin > Pagamentos aparece o registro "approved".
5. Teste também: pagamento recusado (titular `OTHE`), o botão "Já paguei, verificar", e **+ dias / Encerrar** em /prf/usuarios/.
6. Reembolso: devolva o pagamento de teste no painel do Mercado Pago. O acesso deve ser retirado.

## 6. Para cobrar de verdade (depois dos testes)
- Hospedar o site num servidor com https e endereço fixo (o túnel é só para teste).
- Trocar para as **Credenciais de produção** e configurar o webhook na aba **Modo produtivo** (a assinatura secreta é outra).
- `DEBUG = False` no settings.
- Editar o contato e revisar o texto em `prf/templates/prf/termos.html`.
- **Atenção:** quem se cadastra sozinho vira usuário do mesmo Django dos apps angelus, dashboard e obras. Se esses apps só pedem login, essas pessoas conseguiriam entrar neles. Antes de ligar `PRF_CADASTRO_ABERTO=1`, confira se eles exigem permissão de staff. Os novos usuários ficam no grupo "PRF assinantes", o que ajuda a separar.
- Confirme com um contador como declarar a renda (CPF/carnê-leão ou MEI) e a nota fiscal.
