# Cobrança do PRF 2027 (Pix direto, R$ 29,90 por 30 dias)

Desde a versão 22 o pagamento é **só por Pix, direto na sua chave** (por exemplo, a do C6). O Mercado Pago está desligado.

## Como funciona o pagamento
1. A pessoa cria a conta, usa a amostra grátis e toca em **Assinar**. A tela **Planos** mostra o QR code, o Pix copia e cola (com o valor preenchido) e a sua chave.
2. Ela paga no banco dela, volta, escreve o nome de quem fez o Pix e toca em **Já paguei**. Isso **não libera nada**: só cria um aviso.
3. Quando você abre o app como administrador, aparece "1 pagamento Pix para conferir". Toque em **Conferir** (ou abra `/prf/usuarios/`).
4. Confira no **extrato do banco** se o valor caiu, com o mesmo nome. Print de comprovante não serve como prova.
   - **Caiu, liberar 30 dias**: o acesso é liberado na hora. Renovar antes de vencer soma os dias.
   - **Não caiu**: a pessoa vê "não localizado" e pode avisar de novo.
- O site não avisa por e-mail nem por celular: é preciso abrir o app para ver os avisos.
- Reembolso: devolva o Pix pelo app do banco e use **Encerrar** em `/prf/usuarios/`. Encerrar corta todo o acesso da pessoa. Se ela ainda tinha dias de um pagamento anterior, devolva esses dias com **+ dias**.
- Venceu: a pessoa volta para a amostra grátis e os dados de estudo continuam guardados. Faltando 5 dias ou menos, aparece "Renovar" no app.
- Administradores (staff) sempre têm acesso. Tudo fica registrado em Admin > Pagamentos.
- Enquanto `PRF_COBRANCA_ATIVA` não for `1`, ninguém é cobrado e os usuários logados usam o app livremente.

## Ligar o Pix
1. No app do seu banco, crie uma **chave Pix aleatória**. Ela aparece para quem vai pagar; usar CPF, celular ou e-mail mostraria esse dado a qualquer pessoa com conta no site.
2. No servidor (ou no seu computador), coloque no arquivo de variáveis, por exemplo `~/django-site/.env-prf`:
```
export PRF_COBRANCA_ATIVA=1
export PRF_PIX_CHAVE='sua-chave-pix'
export PRF_PIX_NOME='Seu nome como aparece no banco'
export PRF_PIX_CIDADE='Sua cidade'
export PRF_CADASTRO_ABERTO=1
# opcionais:
# export PRF_PIX_PRAZO='até 24 horas'      (prazo de conferência mostrado na tela)
# export PRF_PLANO_PRECO=29.90  PRF_PLANO_DIAS=30  PRF_PLANO_NOME='PRF 2027 - 30 dias'
```
3. Rode `source ~/django-site/.env-prf` antes de iniciar o site e reinicie. Se o site roda como serviço, as variáveis precisam estar na configuração do serviço.
4. **Teste antes de divulgar**: entre com uma conta de aluno, leia o QR code com o app de outro banco e veja se aparecem o seu nome e R$ 29,90. Não há modo de teste no Pix direto: se confirmar, é um Pix de verdade.
- Chave de celular precisa do +55: `+5583999998888`. CPF e CNPJ podem ir com ou sem pontuação.

## Instalar a versão nova
1. `python manage.py dumpdata prf -o ~/prf-antes.json` (cópia de segurança)
2. Troque a pasta `prf/` inteira pela do zip.
3. `python manage.py migrate`
4. Reinicie o site.
Opcional: `python manage.py test prf`.

## Três níveis de acesso (versão 19)
| Quem | O que vê |
|---|---|
| **Visitante sem login** | Em `/prf/`, uma página pública que apresenta o site: o que oferece, a amostra grátis, o preço e os botões **Entrar** e **Criar conta grátis**. Nada do sistema abre sem login (as APIs respondem 401). |
| **Logado sem plano** | O app em modo **amostra grátis**: Início e Questões (Resolver) de **Legislação de Trânsito**, até **10 questões por dia**, com gabarito comentado. Vêm 14 itens do banco do app + 34 de crimes de trânsito (`prf/amostra/questoes.json`). O resto do app aparece com cadeado 🔒 e, ao tocar, abre o convite para assinar. Ao bater o limite aparece "Você usou as 10 questões grátis de hoje" com o botão de assinar. O progresso fica salvo e continua quando a pessoa assina. |
| **Logado com plano ativo** (ou staff) | Acesso total, como antes. |

- O limite é contado **no servidor** (tabela "uso da amostra grátis", uma linha por pessoa e por dia). Refazer a mesma questão no mesmo dia não gasta outra. Vira o dia, zera.
- Cadastro novo cai direto na amostra. Quem tem o plano vencido também volta para a amostra (os dados continuam guardados).
- Blog, mídias e o resto das telas continuam só para quem tem plano.
- Limitação: o banco de questões do app vai junto com a página, então uma pessoa com conhecimento técnico consegue ler itens pelo código do navegador. O limite diário impede o uso normal; não é uma tranca de conteúdo.
- Variáveis novas (opcionais):
  - `PRF_AMOSTRA_QUESTOES` questões por dia (padrão `10`). `0` desliga a amostra: quem não tem plano vai direto para Planos, como na versão 18.
  - `PRF_AMOSTRA_MATERIA` matéria da amostra pelo número da lista do app (padrão `7` = Legislação de Trânsito). Se trocar a matéria, troque também o `prf/amostra/questoes.json` (campos `materia` e `assunto`) ou apague esse arquivo.
- Com `PRF_COBRANCA_ATIVA` desligada, não há amostra nem limite. A página pública aparece mesmo assim (desde a versão 23), com o preço e o aviso "As assinaturas abrem em breve".
- O botão **Criar conta grátis** só aparece com `PRF_CADASTRO_ABERTO=1`. Antes de ligar, coloque a proteção `prf.seguranca.SomentePRF` (LEIA-ME, versão 23). Ligue sempre junto com `PRF_COBRANCA_ATIVA=1`: com a cobrança desligada, quem se cadastra usa tudo de graça.

## Antes de vender
- Site num servidor com https e endereço fixo, com `DEBUG = False`.
- Coloque o contato e revise o texto em `prf/templates/prf/termos.html`.
- **Atenção:** quem se cadastra sozinho vira usuário do mesmo Django dos apps angelus, dashboard e obras. Se esses apps só pedem login, essas pessoas conseguiriam entrar neles. Confira se eles exigem permissão de staff antes de ligar `PRF_CADASTRO_ABERTO=1`. Os novos usuários ficam no grupo "PRF assinantes".
- Confirme com um contador como declarar a renda (CPF/carnê-leão ou MEI) e a nota fiscal.

## Mercado Pago (desligado)
O código continua no app, mas não é usado. Ele só volta a funcionar com `PRF_MP_ATIVO=1`, as credenciais `PRF_MP_ACCESS_TOKEN` e `PRF_MP_WEBHOOK_SECRET`, e **sem** `PRF_PIX_CHAVE` (se a chave Pix estiver preenchida, ela tem preferência).
