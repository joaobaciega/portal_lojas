# Portal das Lojas — protótipo, com os dados reais

Portal onde a loja cliente cadastra os funcionários, lança as vendas de cada um e pede o cashback do mês.
O modelo foi aprovado em 17/12/2026 e, desde então, o banco do portal tem os **dados reais** dos clientes, copiados
do app interno de Controle de Verbas (ver [Dados reais](#dados-reais-do-app-interno)). O portal continua com banco
próprio (SQLite) e, aberto, **não se conecta ao MySQL nem lê o `.env`**: só o importador lê o app interno, em modo
só leitura. Como cada campo entraria no app interno está em [INTEGRACAO.md](INTEGRACAO.md). As respostas de
15/12/2026 já estão aplicadas (ver [Decisões aprovadas](#decisões-aprovadas-respostas-de-15122026)). As otimizações
de 16/12/2026, com o antes e o depois medidos, estão em [Otimizações](#otimizações-16122026). A demonstração com
dados inventados continua disponível num banco à parte (ver [Demonstração](#demonstração-com-dados-fictícios)). O
repositório do GitHub e o link do Streamlit Community Cloud levam só o código e a demonstração (ver
[No GitHub e no Streamlit Community Cloud](#no-github-e-no-streamlit-community-cloud)).

## Como abrir

- **Dois cliques em `portal_lojas\Abrir portal.bat`**. O navegador abre em <http://localhost:8502>.
  Para fechar, feche a janela preta. Se o portal já estiver aberto em outra janela preta, o atalho avisa e abre o
  navegador nele. A janela aberta continua com a versão do código da hora em que foi aberta: depois de uma
  mudança, feche a janela antiga e dê dois cliques de novo.
- Ou, na pasta do projeto:
  `.\.venv\Scripts\python.exe -m streamlit run portal_lojas\app.py --server.address localhost --server.port 8502`
- No Claude Code: configuração **`portal_lojas`** do `.claude/launch.json`.

O portal usa a porta 8502 e pode ficar aberto junto com o app interno (8501). O banco é
`portal_lojas/dados/portal.db`, com os dados reais. Se esse arquivo não existir, a primeira abertura cria um banco
com os dados fictícios da demonstração. O endereço `localhost` (só esta máquina, não a rede) e a porta vão na linha de
comando, e não no `.streamlit/config.toml` do portal, porque esse arquivo também vale no Streamlit Community Cloud,
onde `localhost` impediria o acesso pelo link.

## Dados reais do app interno

Carga de 17/12/2026, pelo `importar_app_interno.py`. A barra lateral e o login mostram "Dados reais do app interno ·
importados em" com a data e a hora da carga.

### Como as lojas entram

- **Loja:** o CNPJ dela (só números, com ou sem pontuação) e a **senha do grupo**, no modelo aprovado: o nome do grupo
  em minúsculas, sem acento e sem espaço, mais `00$` (Dahruj → `dahruj00$`). As lojas do grupo usam a mesma senha.

  | Grupo | Lojas no portal |
  |---|---|
  | Bexp | 2 |
  | Dahruj | 18 |
  | Dealer | 2 |
  | Saga | 4 |
  | Tecar | 3 |
  | sem grupo | Comark, com senha própria no mesmo modelo: o nome da loja + `00$` (`comark00$`) |

  A matriz da Tecar (TECAR AUTOMOVEIS E ASSISTENCIA TECNICA LTDA) está inativa no app interno: entrou inativa e não
  entra no portal.
- **Time interno:** aba "Time interno (simulação)" do login, com o **mesmo login e senha do app interno**. Entram os
  usuários ativos de lá (hoje, `admin`); o usuário de teste `interno` era só do banco fictício.

### O que veio e como

| No app interno | No portal |
|---|---|
| Clientes com CNPJ (31; 30 ativos) | lojas; nome = `clientes.unidade`, com a razão social, a cidade e o grupo |
| Regras (125) | as mesmas 114 regras por loja × cargo × produto; ficaram fora as 4 anuladas (fim antes do início, nunca valeram) e as das lojas sem CNPJ |
| Premiado + vínculo (pessoa × loja × cargo) | um funcionário por vínculo (168; 159 ativos), com os dados de pagamento do premiado. Quem não tem CPF lá entra sem CPF e não recebe até a loja completar |
| Meses já calculados (Outubro e Novembro/2026) | 33 solicitações com o valor de cada pessoa do app interno (complementos incluídos): verba **paga** → "paga" (15); **gerada** → "enviada", aguardando aprovação (18). Aparecem como "enviada por app interno (antes do portal)" e "paga por time interno" |
| Apurações desses meses | as vendas do mês (178 lançamentos), travadas como em todo mês enviado, com uma gravação na trilha |
| Usuários ativos | o login da visão interna (a mesma senha, em bcrypt) |

- **Conferência:** o importador recalcula cada mês importado com as regras e as vendas que vieram e compara, pessoa a
  pessoa, com o valor do app interno. Na carga de 17/12/2026, tudo bateu.
- **Complemento** (diferença de verba paga a menos, da Bexp): entra no valor da pessoa. Se ainda não foi pago, o mês
  fica "paga" com o pago menor que o aprovado e uma observação que a loja vê.
- **Refil sem separar dianteiro e traseiro** (Saga T9 e Tecar): o total aparece em Refil dianteiro, com uma
  observação. As regras dessas lojas são de "qualquer refil", então o valor não muda.
- **Não vieram:** as lojas sem CNPJ (a loja entra pelo CNPJ); os pagamentos anteriores e o saldo, que a loja não vê
  (decisão 4); sell-in e verba unitária, que o portal não usa; passagens e e-mails, que o app interno não tem; a data
  de aprovação, que o app interno não guarda (o mês pago aparece com enviada e paga, sem a etapa aprovada).

### O que falta preencher

A lista sai no fim de cada importação e fica em `portal_lojas/dados/pendencias_importacao.md`, com o que fazer em
cada caso: lojas sem CNPJ, lojas sem regra ou sem equipe, funcionários sem CPF ou sem PIX/conta, conta sem o tipo,
nomes de uma palavra, meses que o app interno calculou e não pagou. A lista tem nomes, mas nunca CPF, chave PIX ou
conta; a pasta `dados/` fica fora do controle de versão.

### Importar de novo

Depois de completar algo no app interno, antes de as lojas começarem a usar o portal:

```
.\.venv\Scripts\python.exe portal_lojas\importar_app_interno.py --simular
.\.venv\Scripts\python.exe portal_lojas\importar_app_interno.py
```

`--simular` mostra o resumo, a conferência e a lista sem trocar nada. A importação pode rodar com o portal aberto
(depois, F5 e entrar de novo). Ela é feita assim:

1. lê o MySQL numa sessão **só leitura**, com a conexão do próprio app interno (a senha do banco não aparece);
2. monta o banco novo num arquivo à parte e confere os valores;
3. copia o banco atual para `portal_lojas/dados/copias/` e só então troca o conteúdo;
4. **recusa** se as lojas ou o time interno já usaram o portal depois da última carga (avisos de cadastro, vendas,
   solicitações, aprovações ou pagamentos na visão interna, devoluções), porque uma carga nova apagaria isso. Diz o
   que encontrou; `--forcar` importa mesmo assim, e a cópia do banco anterior fica em `dados/copias/`.

Na visão interna, com dados reais, aprovar, devolver ou marcar como paga muda só o portal (a loja vê na hora), não o
app interno. A tela avisa isso.

## Demonstração com dados fictícios

O seed não apaga um banco com dados reais: ele para e explica. Para demonstrar com os dados inventados, use outro
arquivo de banco e outra porta, no PowerShell, na pasta do projeto:

```
$env:PORTAL_DB = "$PWD\portal_lojas\dados\demo.db"
.\.venv\Scripts\python.exe portal_lojas\seed.py
.\.venv\Scripts\python.exe -m streamlit run portal_lojas\app.py --server.address localhost --server.port 8503
```

O endereço fica <http://localhost:8503>. Rodar o seed de novo, na mesma janela, recria o banco da demonstração do
zero. `seed.py --forcar` apaga até um banco com dados reais, depois de copiá-lo para `dados/copias/`.

### Logins de teste (dados fictícios)

| Entrar como | Grupo | CNPJ | Senha |
|---|---|---|---|
| Horizonte Veículos Centro | Horizonte | 41.872.305/0001-70 | `horizonte00$` |
| Horizonte Veículos Norte | Horizonte | 41.872.305/0002-51 | `horizonte00$` |
| Serra Azul Automóveis | Serra Azul | 58.126.947/0001-23 | `serraazul00$` |
| Time interno (aba "Time interno (simulação)" do login) | — | login `interno` | `interno2026` |

A senha é a do grupo, no modelo aprovado: o nome do grupo em minúsculas, sem acento e sem espaço, mais `00$`.
As lojas do mesmo grupo usam a mesma senha, e o CNPJ escolhe a loja que abre. Uma loja sem grupo teria senha
própria (no banco fictício todas têm grupo; o caso está nos testes).

No login da loja, o campo **Seu nome** é livre (por exemplo, Marina Couto no Centro): ele fica gravado em cada
alteração de cadastro e em cada lançamento. O CNPJ é só números, digitado com ou sem a pontuação.

### O que está no banco fictício

O seed monta a história em volta da data de hoje: o **mês a solicitar** é sempre o mês anterior ao atual.

| Loja | Mês a solicitar | 3 meses anteriores | Para notar |
|---|---|---|---|
| Centro (10 pessoas) | rascunho, faltando lançar Gustavo e Leandro | enviada · aprovada · paga | Paulo Vitor Azevedo foi cadastrado no começo deste mês (aviso de cadastro); o mês enviado foi devolvido uma vez pelo time interno para conferência e reenviado |
| Norte (10 pessoas) | já enviada | aprovada · paga · paga | Daniela trocou a chave PIX de telefone para e-mail; Ricardo trocou a dele de CPF para e-mail; Marcos foi desativado |
| Serra (11 pessoas) | rascunho, faltando Gabriela, Isabela e Lucas | aprovada · paga · paga | Kléber trocou agência e conta; no mês mais antigo o time interno tirou R$ 8,00 do Lucas, com motivo (é o aviso que já vem na aba Ajustes no aprovado) |

Ricardo Mendes Barros é gerente das duas lojas Horizonte: o mesmo CPF aparece no Centro e no Norte. O Norte trocou
a chave PIX dele e o Centro ficou com a antiga; a visão interna avisa a diferença e usa a do Norte, a informada por
último.

**Regras de cashback (valores fictícios)**, por loja × cargo × produto, como no app interno:

| Grupo | Cargo | Produto | Valor | Sobre |
|---|---|---|---|---|
| Horizonte | Consultor | refil dianteiro | R$ 10,00 | as próprias vendas |
| Horizonte | Consultor | refil traseiro | R$ 5,00 | as próprias vendas |
| Horizonte | Gerente | refil dianteiro | R$ 2,50 | a soma dos Consultores |
| Horizonte | Gerente | refil traseiro | R$ 1,25 | a soma dos Consultores |
| Horizonte | Técnico | qualquer refil | R$ 2,00 | as próprias vendas |
| Serra Azul | Consultor | qualquer refil | R$ 12,00 | as próprias vendas |
| Serra Azul | Vendedor de Peças | qualquer refil | R$ 8,00 | as próprias vendas |
| Serra Azul | Técnico | qualquer refil | R$ 4,00 | as próprias vendas |
| Serra Azul | Chefe de Oficina | qualquer refil | R$ 2,00 | a soma dos Técnicos |

### Roteiro para demonstrar o ciclo

1. Entre como **Centro** (CNPJ, senha do grupo e seu nome).
2. **Funcionários** → "➕ Novo funcionário" → nome, CPF, cargo e chave PIX → *Cadastrar funcionário*.
3. Ainda nele, troque a chave PIX → *Salvar alterações*. O aviso com o antes e o depois aparece no fim da página.
4. **Lançamento de vendas** → mês anterior → o funcionário → passagens, refil dianteiro e traseiro → *Salvar
   lançamento*. Gravar de novo substitui o acumulado; a trilha guarda as duas gravações.
5. **Solicitação do mês** → confira o resumo → marque a confirmação → *Enviar solicitação*.
6. *Sair* → aba **Time interno (simulação)** → **Alterações de cadastro** mostra o aviso; **Solicitações
   recebidas** → abra a do Centro → *Aprovar solicitação* → *Marcar como paga*.
7. *Sair* → entre como Centro → **Histórico** mostra o mês como **paga**.

O que entrou com as respostas de 15/12/2026:

8. Time interno → **Alterações de cadastro**: no alto, o aviso do Ricardo, com dados de pagamento diferentes no
   Centro e no Norte e qual deles vale.
9. **Solicitações recebidas** → abra a do Norte (enviada) → *Devolver para a loja corrigir* → escreva o motivo →
   *Devolver para correção*. Ela sai da lista e aparece em "Devolvidas para a loja corrigir".
10. Entre como **Norte**: a **Solicitação do mês** mostra o motivo, e o mês destrava no **Lançamento de vendas**.
    Corrija e envie de novo; na visão interna ela volta marcada como reenviada depois de devolução.
11. Time interno → aprove a do Norte mudando o aprovado de alguém, com motivo → aba **Ajustes no aprovado**: o
    aviso novo à diretoria, com a loja, o mês, o motivo e as pessoas ajustadas.
12. Em **Funcionários**, com a forma de pagamento "conta", o tipo de conta é CC, PP ou PG.

### Capturas do roteiro

A pasta [`capturas/`](capturas) tem o roteiro acima percorrido no navegador em 15/12/2026, numa janela de
1280 × 843, na ordem abaixo. De 01 a 24 a loja é o Centro, com o funcionário novo Rafael Moreira Lins (passos 1
a 8 e 12); de 25 a 33, a devolução do Norte e a aprovação com ajuste (passos 9 a 11).

| Captura | Tela |
|---|---|
| 01 | login da loja: CNPJ, senha do grupo e seu nome |
| 02 | Funcionários, com a forma de pagamento de cada um (PIX ou conta CC/PP) |
| 03 · 04 | cadastro do Rafael (PIX telefone) e o aviso de cadastro |
| 05 | troca do PIX de telefone para e-mail, com o aviso de antes e depois |
| 06 · 07 | lançamento de Novembro (38 passagens, 9 + 4 refis, prévia de R$ 110,00) e a gravação |
| 08 | trilha de gravações de Novembro (tirada no fim do percurso) |
| 09 · 10 · 11 | Solicitação do mês: rascunho (R$ 1.230,25); resumo e envio, com a confirmação de que as vendas travam e de como corrigir; enviada |
| 12 | login do time interno |
| 13 | Alterações de cadastro: no alto, o aviso do Ricardo (PIX diferente no Centro e no Norte; vale o do Norte, informado por último); embaixo, a troca do PIX do Rafael com antes e depois |
| 14 · 15 · 16 · 17 | Solicitações recebidas; conferência do Centro com os alertas de pagamento; aprovada; paga |
| 18 · 19 | linhas que iriam para a apuração e para o arquivo do Infiniti (tipo de conta CC/PP) |
| 20 · 21 | Histórico com Novembro "paga" e o detalhe do mês |
| 22 | a solicitação paga vista pela loja, com as regras de cashback |
| 23 | cadastro com a forma de pagamento "conta": tipo de conta CC, PP ou PG |
| 24 | Histórico com a coluna Devoluções (Outubro foi devolvido uma vez e reenviado) |
| 25 · 26 · 27 | o time interno devolve a solicitação do Norte com o motivo; ela sai da lista e aparece em "Devolvidas para a loja corrigir" |
| 28 | Norte: a Solicitação do mês volta a rascunho e mostra quem devolveu, quando e o motivo |
| 29 | Norte: Novembro destravado no Lançamento, com o motivo; Aline corrigida de 15 para 17 refis dianteiros |
| 30 | Norte: reenviada, com R$ 1.373,50 (antes, R$ 1.348,50) |
| 31 | visão interna: "Reenviada depois de devolução", com a devolução e o estimado de antes e de agora |
| 32 | aprovada com ajuste: Igor de R$ 8,00 para R$ 6,00, com motivo; aprovado R$ 1.371,50 e o aviso à diretoria |
| 33 | Ajustes no aprovado: um aviso por aprovação, com o motivo à vista. O primeiro (Centro, Outubro) foi aprovado no percurso para conferir um motivo com dois valores em reais; o do Lucas, que vem do seed, fica mais abaixo |

## Testes

```
.\.venv\Scripts\python.exe -m pytest portal_lojas/tests
```

Rodam em bancos temporários (nunca no `dados/portal.db` nem no MySQL) e cobrem: uma loja não vê nem altera funcionários,
vendas, solicitações e histórico de outra, em **cada** função que recebe a loja (`test_isolamento.py`, com um teste
que falha se surgir função nova sem essa verificação); o cashback estimado contra contas feitas à mão com as regras
acima (`test_cashback.py`); o aviso de alteração de PIX com antes e depois e o tipo de conta CC, PP ou PG
(`test_avisos.py`); o lançamento no comportamento da Dahruj (`test_lancamento.py`); o ciclo rascunho → enviada →
aprovada → paga, a devolução para correção, os ajustes para a diretoria e as linhas que iriam para a apuração e
para o Infiniti (`test_solicitacao.py`); o dado de pagamento mais recente quando a pessoa está em duas lojas
(`test_pagamento.py`); o login com a senha do grupo em bcrypt (`test_acesso.py`); o seed (`test_seed.py`); as
telas, incluindo o fluxo completo do roteiro e a devolução (`test_telas.py`); o desempenho: o número de consultas
de cada tela não cresce com o uso, e a abertura não carrega o que a tela de login não usa (`test_desempenho.py`); e a
carga dos dados reais, com um app interno inventado que tem os casos difíceis do de verdade (loja sem CNPJ, sem
regra ou sem equipe, pessoa sem CPF, conta sem tipo, mesma pessoa em duas lojas, complemento pago e a pagar, refil
sem separar, regra anulada): senhas, status e valores, a conferência, a cópia antes de trocar, a recusa depois do uso,
o seed que não apaga dados reais e as telas com os dados importados (`test_importacao.py`).

## No GitHub e no Streamlit Community Cloud

O repositório é só esta pasta (`portal_lojas`). Vão o código, os testes, os documentos e as capturas do roteiro
(feitas em 15/12/2026, com os dados fictícios). **Não vão** `dados/` (o banco com os dados reais, as cópias e a lista
do que falta preencher) nem nenhum outro `*.db`: o `.gitignore` barra. O app interno, o `.env` e o MySQL ficam na
pasta de cima, que não faz parte do repositório. Deixe o repositório **privado**: este README descreve o modelo de
senha dos grupos e cita os clientes.

**Publicar o link**, em <https://share.streamlit.io>, entrando com a conta do GitHub:

1. *Create app* → o repositório do portal, branch `main`, arquivo `app.py`.
2. *Advanced settings* → **Python 3.14**, o mesmo desta máquina. O padrão do Cloud é o 3.12, e a versão não muda
   depois: só apagando o app e publicando de novo.
3. *Deploy*. O endereço fica `https://<nome>.streamlit.app` (o nome pode ser escolhido em *App URL*).

Com o repositório privado, o app nasce visível só para quem você convidar por e-mail (botão *Share*). Para abrir a
qualquer pessoa com o link: *Share* → tornar o app público (o código continua privado). O Cloud gratuito permite um
app privado por vez.

**O que o link mostra**: sem o `dados/portal.db`, a primeira abertura cria o banco da demonstração, com os dados
fictícios (a barra lateral diz "Protótipo · dados fictícios", e os logins estão em
[Logins de teste](#logins-de-teste-dados-fictícios)). O Cloud não guarda o que o app grava: quando o app dorme (12
horas sem acesso) ou é reiniciado, o banco volta ao da demonstração. Serve para mostrar o portal, não para as lojas
usarem.

**Para os dados reais irem para o link**, faltam três coisas da próxima fase: um banco permanente fora do Streamlit
(o Cloud roda nos Estados Unidos, o que pesa na LGPD para CPF e PIX; ver a seção 4 do [INTEGRACAO.md](INTEGRACAO.md));
senha com troca obrigatória no primeiro acesso e limite de tentativas no servidor (ver
[Limites](#limites-do-protótipo)); e a carga apontando para esse banco. Até lá, os dados reais ficam só nesta
máquina, e o `Abrir portal.bat` continua abrindo o portal em <http://localhost:8502>.

**Atualizar o link**: cada commit enviado ao GitHub (no GitHub Desktop, *Commit to main* e depois *Push origin*)
atualiza o app sozinho.

## Estrutura

```
portal_lojas/
  app.py               entrada do Streamlit: login e menu por perfil (loja ou time interno)
  importar_app_interno.py  carrega os dados reais do app interno (MySQL só leitura) e lista o que falta preencher
  seed.py              recria o banco do zero com os dados fictícios (recusa apagar um banco com dados reais)
  Abrir portal.bat     abre o portal com o .venv do projeto, só nesta máquina (localhost), na porta 8502
  requirements.txt     o que o Streamlit Community Cloud instala (as versões testadas aqui)
  .gitignore           o que nunca vai para o GitHub: dados/, qualquer *.db e os arquivos gerados ao rodar
  .gitattributes       quebras de linha do repositório (LF; o .bat em CRLF)
  portal/              regras, sem Streamlit
    modelos.py           tabelas (SQLAlchemy)
    servicos.py          tudo o que a loja faz; toda função recebe a loja logada e filtra por ela
    calculo.py           cashback por cargo × produto (cópia do motor do app interno)
    interno.py           simulação do lado interno: aprovar, devolver para correção, marcar como paga, ajustes
                         para a diretoria, dado de pagamento mais recente, linhas de apuração e do Infiniti
    texto.py             CPF, CNPJ, PIX e conta bancária (mesmas regras do app interno), datas e valores
    importacao.py        a carga do app interno: leitura só leitura, montagem, conferência, proteção e pendências
    dados_ficticios.py   os dados inventados e a criação do banco da demonstração
  telas/               uma tela por arquivo (Streamlit), sem regra de negócio
  tests/               pytest
  capturas/            as telas do roteiro, percorrido no navegador
  dados/               fora do controle de versão (tem nomes de pessoas):
    portal.db            o banco SQLite, com os dados reais
    pendencias_importacao.md  o que falta preencher, da última importação
    copias/              cópia do banco antes de cada importação (e antes de seed.py --forcar)
  .streamlit/          tema do portal, aqui e no Cloud (não muda a configuração do app interno)
```

## Decisões aprovadas (respostas de 15/12/2026)

| # | Pergunta | Resposta | No protótipo |
|---|---|---|---|
| 1 | Login da loja | uma senha comum por grupo, no modelo `grupo00$` | senha do grupo (`horizonte00$`, `serraazul00$`); o CNPJ escolhe a loja; "Seu nome" continua |
| 2 | Mesma pessoa em duas lojas | vale o dado de pagamento mais recente | as linhas do Infiniti usam o informado por último; a visão interna avisa quando as lojas divergem |
| 3 | Correção depois do envio | precisa de uma opção de correção | o time interno devolve com motivo (antes da aprovação); a loja corrige e reenvia; as devoluções ficam no histórico |
| 4 | Saldo do grupo para a loja | não; por enquanto, só para os diretores | o portal não mostra saldo |
| 5 | Tipo de conta no Infiniti | CC, PP e PG | o cadastro só aceita esses códigos (PG lido como conta de pagamento) |
| 6 | Passagens no app interno | sim | vão para `apuracoes.qtd_passagens`, coluna nova (ver INTEGRACAO.md) |
| 7 | Desativar | é o vínculo com a loja, não a pessoa | já era assim |
| 8 | Regras visíveis para a loja | pode | já era assim |
| 9 | Ajuste do aprovado | sim, e avisar a diretoria | aba **Ajustes no aprovado** e aviso ao aprovar; o e-mail é da próxima fase |
| 10 | CNPJ alfanumérico | não; só números, no modelo atual | já era assim |

## Decisões tomadas

Decisões de rotina que o pedido deixou comigo. As de integração estão no [INTEGRACAO.md](INTEGRACAO.md).

1. **Login por loja, com a senha do grupo e o nome de quem usa.** Entra-se com o CNPJ da loja e a senha do grupo,
   guardada uma vez por grupo em bcrypt (como `usuarios.senha_hash` do app interno). Como várias pessoas da loja
   usam o mesmo login, ele pede **Seu nome**, que vai em cada aviso ("quem mudou") e em cada gravação da trilha. A
   senha precisa ter pelo menos 6 caracteres (antes eram 8): o modelo aprovado dá 7 para um grupo de 4 letras.
2. **O CNPJ define o que a loja vê.** A loja da sessão é gravada no login e nenhuma tela aceita loja vinda de fora
   (URL ou campo). Registro de outra loja responde "não encontrado", sem revelar que existe.
3. **Erro de login genérico** ("CNPJ ou senha inválidos") e o mesmo tempo de resposta para CNPJ desconhecido.
   Depois de 5 tentativas erradas no mesmo navegador, espera de 60 segundos (demonstração: no app de verdade o
   limite fica no servidor).
4. **Cargo de uma lista fechada**: os cargos que têm regra na loja. Assim todo funcionário cai numa regra.
5. **Dados de pagamento: PIX ou conta, nunca os dois.** Tipos de chave PIX são os do app interno (CPF, telefone,
   e-mail). Chave do tipo CPF em branco usa o CPF do funcionário e não pode ser o CPF de outra pessoa. Conta:
   banco com 3 dígitos (001, 077), tipo de conta com os códigos do Infiniti (CC, PP ou PG), agência e conta só com
   números e com os zeros à esquerda, dígitos em campos separados (0–9 ou X), tudo gravado como texto, nos tamanhos
   das colunas de `premiados`.
6. **A alteração vale na hora** e grava um aviso por ação com cada campo alterado (antes → depois), quem e quando.
   Salvar sem mudança não gera aviso. Cadastro, desativação e reativação também geram aviso.
7. **Desativar não apaga**: a pessoa sai do lançamento e das próximas solicitações; os meses lançados continuam;
   dá para reativar.
8. **A mesma pessoa pode estar em duas lojas**: um cadastro em cada loja, com o mesmo CPF, e cada loja só mexe no
   seu. Para pagar, vale o dado de pagamento informado por último, em qualquer das lojas (só PIX e conta contam;
   mudar o e-mail ou o cargo não conta).
9. **Lançamento como na Dahruj**: meses dos últimos 6, o atual primeiro e selecionado; valor acumulado do mês que
   substitui o anterior; toda gravação vira evento na trilha, mesmo sem mudança; exclusão por engano com
   confirmação, registrada na trilha com zeros; prévia com aproveitamento (refil dianteiro ÷ passagens), refis e
   cashback estimado. A trilha mostra Nº da gravação no mês e "no período" (diferença para a gravação anterior).
10. **Quem ganha só sobre a soma de outro cargo** (Gerente, Chefe de Oficina) aparece como "não lança"; o
    cashback dele sai das vendas da equipe.
11. **Solicitação**: abre em rascunho na primeira venda lançada do mês; o estimado é recalculado na hora até o
    envio. A tela abre no mês anterior e orienta que a solicitação é feita no início do mês. Sem trava de data:
    dá para enviar qualquer mês (avisa quando o mês ainda não terminou). No envio ficam gravados as quantidades e
    o estimado de cada pessoa, e as vendas do mês travam. Quem tem cashback precisa ter dados de pagamento; quem
    está sem lançamento só gera aviso. Para corrigir depois do envio, a loja pede ao time interno, que devolve a
    solicitação: ela volta a rascunho, as vendas destravam e a loja vê o motivo na Solicitação e no Lançamento.
12. **Na simulação interna**, o aprovado começa igual ao estimado e pode ser ajustado por pessoa, com motivo
    obrigatório que a loja vê no Histórico; cada aprovação com ajuste vira um aviso na aba **Ajustes no
    aprovado** (o aviso à diretoria), com loja, mês, quem aprovou, o motivo e as pessoas ajustadas. A devolução para correção só vale para solicitação enviada, exige motivo (até 300 caracteres) e
    guarda o envio desfeito (quando, quem e o estimado). Depois da aprovação, a correção segue pelo app interno
    (estorno ou complemento). "Paga" grava o aprovado como pago (no app interno é a confirmação do envio do
    arquivo do Infiniti).
13. **Seed determinístico** (mesma semente: no mesmo dia sai sempre igual), com CPFs e CNPJs inventados de dígito
    verificador válido, telefones inventados e e-mails no domínio reservado `example.com`.
14. **Visual**: tema claro com cor verde-petróleo, para não confundir com o app interno; menu lateral com as
    quatro telas da loja (escondido na tela de login); valores em R$ alinhados à direita, como no app interno.
15. **Depois de gravar, a tela continua no mesmo funcionário e no mesmo mês.** Os seletores mostram o status
    ("falta lançar", "enviada", o cargo), que muda com a gravação; o portal regrava a escolha para o navegador não
    voltar sozinho para o primeiro da lista. Achado ao percorrer o roteiro no navegador; coberto em `test_telas.py`.
16. **Feito para caber num notebook (1280 px).** Tabelas mostram até 15 linhas sem rolagem interna (a equipe
    inteira da loja); listas maiores rolam dentro da tabela. Nas tabelas de avisos, primeiro quando, funcionário,
    campo, antes e depois (e quem mudou); na visão interna, a coluna da loja vem depois e some quando uma loja está
    filtrada. Na Solicitação, três números grandes (estimado, aprovado, pago) e a contagem de pessoas no texto.

Na carga dos dados reais (17/12/2026):

17. **Loja sem grupo** (Comark) tem a senha no mesmo modelo, com o nome da loja: `comark00$`.
18. **Os meses que o app interno já calculou entram com os valores dele**, sem recalcular: o status vem das verbas
    (gerada ou solicitada → enviada; aprovada → aprovada; paga → paga). Verba estornada não entra. Se as verbas de um
    mês estiverem em status diferentes, fica o mais atrasado e o mês vai para a lista. Quem enviou é "app interno
    (antes do portal)" e quem pagou é "time interno": quem registrou o pagamento no app interno não importa para a
    loja. Assim a loja vê o histórico que já existe, e o mês a solicitar agora (Novembro, para quem ainda não tem)
    abre em branco.
19. **Funcionário sem CPF entra**, para a loja completar no portal; sem CPF, não recebe. Na edição, a tela avisa que
    falta o CPF.
20. **Conta sem o tipo entra sem o tipo.** Na tela, o tipo de conta abre sem escolha (antes abria em CC), para
    ninguém gravar CC sem conferir.
21. **Refil sem separar** entra em Refil dianteiro, com observação para a loja (o portal sempre separa).
22. **Lojas sem CNPJ ficam fora** e vão para a lista: o CNPJ é o login da loja.
23. **Loja sem regra** entra, e o cadastro de funcionários avisa que os cargos vêm das regras.

Na publicação no GitHub (17/12/2026):

24. **O repositório é a pasta `portal_lojas`, sozinha.** O app interno, o `.env` e o MySQL ficam fora por não
    estarem na pasta, sem depender de uma regra do `.gitignore`; `dados/` e qualquer `*.db` ficam fora pelo
    `.gitignore`.
25. **Endereço e porta saíram do `.streamlit/config.toml`** e foram para a linha de comando (`Abrir portal.bat`,
    `.claude/launch.json` e os comandos deste README): no Cloud, `localhost` impediria o acesso pelo link; aqui, o
    portal com os dados reais continua atendendo só nesta máquina.
26. **`requirements.txt` com as versões testadas** (Streamlit 1.67, SQLAlchemy 2.1.8, bcrypt 5.0, pandas 3.1.1) e só
    o que o portal usa aberto: o pytest e o driver do MySQL ficam de fora, porque o Cloud só abre o portal.

## Otimizações (16/12/2026)

Medidas neste notebook, antes e depois. As telas, os textos e o banco não mudaram: mudou só quanto tempo a abertura
leva e quantas consultas ao banco cada tela faz.

**Abertura do portal**

| | Antes | Depois |
|---|---|---|
| Checagem de porta do `Abrir portal.bat`, a cada dois cliques | 1,2 s (PowerShell) | 0,09 s (`netstat`) |
| Do navegador abrir até o botão **Entrar** aparecer (servidor recém-aberto; duas rodadas) | 3,4 s e 3,1 s | 1,3 s e 1,4 s |

Na abertura, o portal calculava um hash de senha "falso", o que respondia no mesmo tempo para CNPJ desconhecido, e
gastava 0,3 s com isso. Agora o hash vem pronto no código, com o mesmo custo das senhas de verdade. A abertura também
carregava o pandas (0,8 s), que só a tabela editável da visão interna usa. Agora ele carrega depois que a tela de
login aparece, enquanto a pessoa digita.

**Consultas ao banco por tela**

No SQLite do protótipo, cada consulta custa menos de 1 ms. No app de verdade, com o MySQL na rede, cada uma é uma ida
e volta ao servidor. Algumas telas faziam uma consulta por aviso, por mês ou por solicitação e ficavam mais lentas a
cada mês de uso. Agora cada tela busca tudo de uma vez:

| Tela | Banco do seed: antes → depois | Depois de muito uso¹: antes → depois |
|---|---|---|
| Funcionários | 4 → 4 | 33 → 4 |
| Lançamento de vendas | 16 → 10 | 18 → 10 |
| Solicitação do mês | 12 → 7 | 12 → 7 |
| Histórico | 15 → 12 | 21 → 17² |
| Visão interna: alterações de cadastro | 20 → 6 | 140 → 6 |
| Visão interna: solicitações recebidas | 25 → 11 | 115 → 11 |
| Visão interna: ajustes no aprovado | 2 → 1 | 2 → 1 |

¹ 500 gravações de vendas e 300 alterações de cadastro a mais. ² O volume abriu um mês novo em rascunho, que entra
no Histórico com o estimado do momento. O número não cresce com os avisos nem com as gravações.

Com muito uso, cada clique na visão interna caiu de 99 ms para 24 ms (alterações) e 36 ms (solicitações) no
servidor. `tests/test_desempenho.py` mede cada tela no banco do seed e de novo depois de muito uso, e falha se o
número de consultas crescer.

Ficaram de fora, por não valerem a mudança no protótipo:
- índices novos: com estes volumes, o SQLite responde em menos de 1 ms;
- o modo WAL do SQLite: o banco fica no OneDrive, que sincroniza mal os arquivos extras do WAL.

## Limites do protótipo

- Sem e-mail (recuperação de senha, aviso de status, aviso à diretoria), sem os dados reais na internet e sem
  integração real: são da próxima fase. No Streamlit Community Cloud vai só a demonstração, que volta ao começo
  quando o app reinicia.
- A sessão é a do Streamlit: apertar F5 desconecta e pede login de novo.
- **Os dados reais são uma cópia do dia da carga.** O que mudar no app interno (regras, lojas, equipes, pagamentos)
  só chega ao portal com outra importação, e a importação só pode ser refeita enquanto as lojas não usam o portal
  (depois, ela recusa para não apagar o que elas fizeram). E o que as lojas fizerem no portal não chega ao app
  interno. A ligação contínua nos dois sentidos é a decisão da seção 4 do [INTEGRACAO.md](INTEGRACAO.md).
- **Senha do grupo**: no modelo aprovado, quem sabe o nome do grupo sabe a senha, e o CNPJ da loja é público. Com
  ela, qualquer pessoa poderia trocar o PIX de um funcionário e desviar o cashback. Para o app de verdade, a
  recomendação é usar o modelo só como senha de primeiro acesso, com troca obrigatória, e limitar as tentativas no
  servidor.
