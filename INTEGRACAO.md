# Integração do portal com o app interno

Como o que a loja envia pelo portal entraria no app interno de Controle de Verbas. Tabelas e colunas citadas de
`verbas/modelos.py`; serviços de `verbas/servicos/`. No protótipo nada disso está ligado: o portal tem banco próprio.
Já inclui as respostas de 15/12/2026: senha por grupo, tipo de conta CC/PP/PG, dado de pagamento mais recente,
devolução para correção, passagens e aviso de ajuste à diretoria. O caminho inverso, do app interno para o portal,
já existe como carga única: é como os dados reais entraram no portal em 17/12/2026 (seção 5).

## 1. Campo a campo

**Loja (login)** — uma loja do portal é uma linha de `clientes`; entra com o CNPJ dela e a senha do grupo.

| Portal | App interno |
|---|---|
| CNPJ (`lojas.cnpj`) | `clientes.cnpj` — é por ele que o portal acha o cliente (só números, com dígito verificador) |
| Razão social, nome, cidade | `clientes.razao_social`, `clientes.unidade`, `clientes.cidade` |
| Grupo | `clientes.grupo_id` → `grupos.nome` |
| Loja ativa (`lojas.ativo`; inativa não entra) | `clientes.ativo` |
| Senha do grupo, a mesma para as lojas do grupo (no portal, `grupos.senha_hash`, bcrypt) | **sem lugar**: `grupos` só tem `nome` (seção 3) |
| Senha de loja sem grupo (`lojas.senha_hash`) | **sem lugar** (seção 3) |

O login do time interno na simulação (`usuarios_internos`) faz o papel de
`usuarios` (`login`, `nome`, `senha_hash`). No app de verdade ele não existe no portal: aprovar, devolver e pagar
acontecem no app interno.

**Funcionário → premiado + vínculo.** A pessoa é um `premiados` (um por CPF); a loja e o cargo dela são um
`vinculos` (premiado × cliente × cargo).

| Portal (`funcionarios`) | App interno |
|---|---|
| CPF | `premiados.cpf` (único: chave para achar a pessoa) |
| Nome | `premiados.nome` |
| E-mail | `premiados.email` |
| Tipo da chave PIX / chave PIX | `premiados.tipo_chave_pix` / `premiados.chave_pix` (mesmos tipos: cpf, telefone, email) |
| Banco, tipo de conta | `premiados.codigo_banco`, `premiados.tipo_conta` — o tipo vai como o Infiniti aceita: CC (corrente), PP (poupança) ou PG (conta de pagamento) |
| Agência e dígito | `premiados.agencia`, `premiados.digito_agencia` |
| Conta e dígito | `premiados.conta`, `premiados.digito_conta` |
| Cargo | `vinculos.cargo_id` → `cargos.nome` (trocar o cargo = vínculo novo, porque o vínculo é único por cargo) |
| Loja | `vinculos.cliente_id` |
| Ativo / desativado | `vinculos.ativo` — **não** `premiados.ativo`, porque a pessoa pode seguir ativa em outra loja (confirmado em 15/12/2026) |

Os tamanhos de coluna do portal são os de `premiados` e os valores são gravados como o app interno grava (só
dígitos no CPF e no telefone, e-mail minúsculo, banco com 3 dígitos, zeros à esquerda preservados).

**Mesma pessoa em duas lojas: vale o dado de pagamento mais recente** (decisão de 15/12/2026). No portal, cada loja
tem o seu cadastro e só mexe nele. `premiados` guarda um só PIX ou conta por CPF e fica com o **informado por
último**: o aviso mais recente, de qualquer loja, que mexeu em PIX ou conta. Mudar só o e-mail ou o cargo não conta.
A visão interna avisa quando duas lojas divergem e mostra qual vale.

**Lançamento → apuração.** O que entra é o acumulado final do mês, gravado no envio.

| Portal | App interno |
|---|---|
| Funcionário + mês | `apuracoes.vinculo_id` + `apuracoes.competencia` (AAAA-MM; único por vínculo e mês) |
| Refil dianteiro | `apuracoes.qtd_dianteira` |
| Refil traseiro | `apuracoes.qtd_traseira` |
| — | `apuracoes.qtd_refil` = 0 (o portal sempre separa dianteiro e traseiro) |
| Passagens | `apuracoes.qtd_passagens` — **coluna nova, aprovada** em 15/12/2026 (o app interno vai usar no aproveitamento) |
| Origem | `apuracoes.origem` = `"portal"` (valor novo; a coluna já é texto) |
| Trilha de gravações (quem, quando, Nº, no período) | **sem lugar** (o app interno guarda só o valor final) |

**Solicitação → verbas.** O valor que vale é o que o app interno calcula a partir da apuração.

| Portal (`solicitacoes`) | App interno |
|---|---|
| Cashback estimado por pessoa | comparar com `verbas.valor` gerado por `calcular_mes` (uma linha por regra: `verbas.regra_id`, `produto`, `base`, `quantidade`, `valor_unitario`) |
| Status enviada | `verbas.status` = `gerada` e depois `solicitada` |
| Devolvida para correção (quem, quando, motivo, o envio desfeito; no portal, `solicitacao_devolucoes`) | as verbas do mês saem com `saldo.estornar`, motivo em `verbas.motivo_estorno`; o pedido em si fica **sem lugar** (seção 3) |
| Status aprovada / valor aprovado | `verbas.status` = `aprovada`; o aprovado é a soma de `verbas.valor` do cliente no mês |
| Status paga / valor pago, paga em/por | `verbas.status` = `paga`, `verbas.paga_em`, `verbas.paga_por`, `verbas.arquivo_id` → `arquivos_infiniti` (`confirmado_em`, `confirmado_por`) |
| Enviada em/por, aprovada em/por | **sem lugar**: `verbas` só guarda `calculada_em`/`calculada_por` e `paga_em`/`paga_por` (ver seção 3) |
| Motivo do ajuste (a loja vê) | em parte: `verbas.motivo_estorno`, `verbas.motivo_complemento`, `excecoes_saldo.motivo` |
| Ajuste no aprovado por pessoa → aviso à diretoria | **sem lugar** (seção 3) |
| Regras mostradas à loja (confirmado em 15/12/2026) | leitura de `regras` (`cliente_id`, `cargo_id`, `produto`, `valor`, `base`, `vigencia_inicio`, `vigencia_fim`) e `regra_cargos_base.cargo_id` |

A loja **não** vê o saldo do grupo (decisão de 15/12/2026): ele fica só para a diretoria, no app interno.

**Linha do arquivo do Infiniti** (aba "Conta Corrente", `COLUNAS` em `verbas/servicos/infiniti.py`): uma por CPF
com valor, montada por `montar_linhas` a partir de `premiados` — ou seja, dos dados que a loja cadastrou (o mais
recente, quando a pessoa está em mais de uma loja).

| Coluna | Vem de |
|---|---|
| CPF_CNPJ, NOME, EMAIL | `premiados.cpf`, `premiados.nome`, `premiados.email` |
| CNPJ_EMPRESA | vazio, como o app interno grava hoje |
| CODIGO_BANCO, TIPO_CONTA, AGENCIA, DIGITO_AGENCIA, CONTA, DIGITO_CONTA | as colunas de mesmo nome em `premiados` (texto, zeros preservados; TIPO_CONTA = CC, PP ou PG) |
| TIPO_CHAVE_PIX, CHAVE_PIX | `premiados.tipo_chave_pix`, `premiados.chave_pix` |
| VALOR | soma de `verbas.valor` da pessoa no arquivo |

A conferência de dados de pagamento é a mesma dos dois lados (`dados_de_pagamento_ok`: CPF e PIX, ou CPF e banco +
agência + conta). O portal não deixa enviar a solicitação se alguém com cashback estiver sem eles.

## 2. O ciclo da solicitação

```
PORTAL                                     APP INTERNO
rascunho    a loja lança e regrava          nada chega
   │ a loja clica Enviar
enviada     as vendas do mês travam  ───►   VIRA APURAÇÃO aqui: para cada pessoa, acha o premiado pelo CPF
   │                                        (ou cria), o vínculo por CNPJ + cargo (ou cria) e grava apuracoes
   │                                        com origem "portal" → calcular_mes → verbas "gerada"
   │                                        → saldo.solicitar (confere o saldo do grupo) → "solicitada"
   ├─ devolvida para correção        ◄───   o time interno devolve, com motivo: saldo.estornar das verbas do mês
   │  (volta a rascunho; a loja vê          (motivo em motivo_estorno). A loja corrige e reenvia: a apuração é
   │   o motivo e reenvia)                  regravada (única por vínculo e mês) e calcular_mes roda de novo
aprovada    a loja vê o aprovado     ◄───   saldo.aprovar → verbas "aprovada" (ajuste por pessoa → aviso à diretoria)
paga        a loja vê o pago         ◄───   gerar_arquivo_infiniti + confirmar_envio → verbas "paga"
                                            (ou registrar_pago_fora_do_app)
```

- A solicitação vira apuração **no recebimento da solicitação enviada**, no lugar da importação da planilha
  (`importar_apuracao`) ou da grade (`salvar_apuracao_manual`). Como o portal manda CPF, CNPJ e cargo, não há
  casamento por nome nem fila de `pendencias_apuracao`.
- **Devolução só antes da aprovação** (decisão de 15/12/2026). Depois de aprovada, a correção segue pelos caminhos de
  hoje: `saldo.estornar` ou, já paga, `saldo.complementar_verba_paga`. O recálculo é permitido com as verbas
  estornadas, como hoje.
- Se o mês estiver fechado no app interno (`eventos_fechamento`), a apuração é recusada, como hoje.
- Se o saldo do grupo não cobrir, vale a regra atual (`excecoes_saldo`, exceção do administrador).
- Os avisos de cadastro chegam a qualquer momento, independentes da solicitação, e atualizam `premiados` e
  `vinculos` na hora (a loja tem a palavra final; entre duas lojas, vale o dado de pagamento mais recente).

## 3. O que não tem lugar no app interno hoje

| Do portal | O que precisaria ser criado |
|---|---|
| Passagens (e o aproveitamento) | coluna `apuracoes.qtd_passagens` — **aprovada** em 15/12/2026 |
| Login da loja: CNPJ + senha comum do grupo | coluna `grupos.senha_hash` (bcrypt) e, para loja sem grupo, uma senha por linha de `clientes`. Recomendação: o modelo nome do grupo + "00$" é fácil de adivinhar; usar como senha de primeiro acesso, com troca obrigatória |
| Aviso de alteração de cadastro (antes, depois, quem, quando) | tabela de histórico de cadastro (ex.: `alteracoes_cadastro` + campos), ligada a `premiados`/`vinculos`; é dela que sai o "informado por último" do dado de pagamento |
| Trilha de cada gravação do lançamento | fica no portal; se for útil no interno, tabela como `lancamentos_historico` |
| A solicitação como um pedido (status por loja e mês, estimado, enviada em/por, aprovada em/por, devoluções) | tabela `solicitacoes_portal` (cliente, competência, status, estimado, datas e quem) com o histórico de devoluções (quem, quando, motivo, envio desfeito), como `solicitacao_devolucoes` do portal; hoje o status existe só linha a linha em `verbas.status` |
| Aviso à diretoria quando o aprovado fica diferente do estimado | registro do ajuste por pessoa (estimado, aprovado, diferença, motivo, quem, quando) e a mensagem para a diretoria a cada aprovação com ajuste (o e-mail é da próxima fase); no protótipo, aba "Ajustes no aprovado" |
| Tipo de conta só CC, PP ou PG | `premiados.tipo_conta` aceita qualquer texto hoje: validar também no cadastro do app interno |
| Quem da loja fez cada coisa | texto livre hoje no portal; no interno, `importacoes.usuario_id` aponta para um usuário interno |
| Observação do ajuste para a loja | um campo de observação por solicitação, visível à loja |

## 4. Decisões para a fase do app de verdade

**Como o portal chega à internet**

1. **Hospedagem gerenciada** (serviço que roda o app e entrega HTTPS pronto). Troca: pouca manutenção e
   publicação rápida, mas CPF e PIX passam a ficar num provedor externo (contrato e LGPD) e o banco precisa estar
   acessível a ele.
2. **Servidor próprio na nuvem** (uma máquina virtual com HTTPS). Troca: controle total e custo previsível, mas
   alguém precisa cuidar de atualização, backup e segurança.
3. **Publicar da máquina da empresa por um túnel seguro.** Troca: mais rápido e barato, banco ao lado, mas o portal
   cai quando a máquina ou a internet do escritório caem, e a rede interna fica mais perto da internet.

Vale para os três: o Streamlit serve para validar com poucas lojas; para muitas lojas e uso no celular, sessão
que não cai no F5 e limite de tentativas no servidor pedem um app web comum (o `portal/` já separa as regras das
telas para essa troca). Com a senha comum por grupo, o limite de tentativas no servidor passa a ser obrigatório.

**Como o portal conversa com o MySQL**

1. **Banco compartilhado** (o portal grava direto em tabelas novas do MySQL do app interno). Troca: sem
   sincronização e dados sempre iguais, mas o MySQL passa a aceitar conexão de fora, e qualquer mudança de tabela
   afeta os dois apps ao mesmo tempo.
2. **API** (um serviço pequeno ao lado do app interno recebe "solicitação enviada" e "alteração de cadastro" e
   devolve status, valores e devoluções). Troca: o MySQL fica fechado e a validação fica num lugar só, mas é mais
   código para escrever e manter (o app interno hoje não tem API).
3. **Exportação e importação** (o portal mantém o próprio banco; o app interno puxa as solicitações enviadas e os
   avisos — por botão "Receber do portal" ou de tempos em tempos — e devolve status, valores e devoluções). Troca: o
   mais isolado e o mais parecido com o fluxo de planilha de hoje, mas há atraso entre o envio e o recebimento e o
   cadastro existe em dois lugares (precisa tratar conflito e não importar duas vezes).

A carga de 17/12/2026 (seção 5) já é a metade "app interno → portal" do caminho 3, mas como carga única: ela
substitui o banco do portal inteiro e recusa rodar depois que as lojas usam o portal. Para seguir por esse caminho,
falta torná-la incremental (atualizar regras, lojas e equipes sem apagar o que as lojas fizeram) e escrever a volta.

## 5. A carga dos dados reais: app interno → portal

`portal_lojas/importar_app_interno.py` (regras em `portal/importacao.py`) lê o MySQL numa sessão só leitura, com
a conexão do próprio app interno (`verbas.config.url_banco`), monta um banco novo do portal, confere e só então
troca o banco atual, que fica copiado em `portal_lojas/dados/copias/`. Como cada coisa entra:

| App interno | Portal |
|---|---|
| `grupos.nome` | `grupos.nome`; `grupos.senha_hash` = bcrypt do modelo aprovado (nome do grupo + `00$`) |
| `clientes` com `cnpj` válido: `cnpj`, `razao_social`, `unidade`, `cidade`, `grupo_id`, `ativo` | `lojas.cnpj`, `razao_social`, `nome` (= `unidade`), `cidade`, `grupo_id`, `ativo`. Loja sem grupo: `lojas.senha_hash` com o nome da loja + `00$` |
| `clientes` sem `cnpj` | **não entra** (a loja entra pelo CNPJ): vai para a lista do que falta preencher |
| `regras` (`cargo_id` → `cargos.nome`, `produto`, `valor`, `base`, `vigencia_inicio`, `vigencia_fim`) e `regra_cargos_base` | `regras` (`cargo`, `produto`, `valor`, `base`, `cargos_base` com os nomes separados por `;`, vigências). Regra com fim antes do início (anulada) não entra |
| `vinculos` (`premiado_id`, `cliente_id`, `cargo_id`, `ativo`) + `premiados` (`nome`, `cpf`, `email`, PIX, banco, agência, conta) | um `funcionarios` por vínculo: os dados da pessoa, o cargo do vínculo e `ativo` = `vinculos.ativo`. CPF, PIX ou e-mail inválidos entram vazios; conta sem `tipo_conta` entra sem tipo |
| `apuracoes` (`qtd_dianteira`, `qtd_traseira`, `qtd_refil`) | `lancamentos` e uma linha de `lancamentos_historico` por pessoa e mês, com `quem` = "app interno (antes do portal)" (menos quem só ganha sobre a soma de outro cargo e não vendeu nada, que no portal "não lança"); refil dianteiro = `qtd_dianteira` + `qtd_refil`, traseiro = `qtd_traseira`, passagens = 0. As quantidades também vão para os itens da solicitação |
| `verbas` de cada loja e mês (menos as estornadas) | `solicitacoes` + `solicitacao_itens`: estimado e aprovado de cada pessoa = a soma das verbas dela (complementos incluídos); status pelas verbas principais (gerada ou solicitada → enviada, aprovada → aprovada, paga → paga); `enviada_em` = a primeira `calculada_em`; `paga_em` = a última `paga_em`; `valor_pago` = a soma das verbas pagas |
| `verbas.motivo_complemento` | observação da solicitação (`obs_interna`, a loja vê): o valor do complemento e se já foi pago |
| `usuarios` ativos com senha bcrypt | `usuarios_internos` (`login` em minúsculas, `nome`, o mesmo `senha_hash`) |

**O que não cabe no portal ou não veio:**

| Do app interno | Por quê |
|---|---|
| `pagamentos_anteriores`, saldo do grupo | a loja não vê saldo (decisão de 15/12/2026) |
| `lancamentos_sellin`, `produtos`, `verbas_unitarias`, `importacoes`, `arquivos_infiniti`, `eventos_fechamento`, `excecoes_saldo` | o portal não usa: são do cálculo de saldo e do pagamento, que seguem no app interno |
| `qtd_refil` separado de dianteiro e traseiro | o portal sempre separa: o total entra em Refil dianteiro, com observação; as regras dessas lojas são de "qualquer refil", então o valor não muda |
| `verbas.calculada_por`, `paga_por`, `obs_pagamento`, `arquivo_id` | a loja vê "paga por time interno"; quem registrou e como foi pago ficam no app interno |
| Quando o mês foi aprovado | `verbas` não guarda (seção 3): o mês pago aparece sem a etapa "aprovada em" |
| Passagens | o app interno ainda não tem (`apuracoes.qtd_passagens`, aprovada, seção 3) |
| `cliente_apelidos`, `apelidos_premiado`, `pendencias_apuracao` | servem para casar nomes de planilha; o portal recebe CPF, CNPJ e cargo |

**Conferência:** o importador recalcula cada mês importado com o motor do portal (`portal/calculo.py`, cópia do
motor do app interno), as regras vigentes no fim do mês e as vendas importadas, e compara pessoa a pessoa com a soma
de `verbas.valor`. Na carga de 17/12/2026 os 33 meses bateram centavo a centavo: as regras, as quantidades e os
complementos entraram certos.
