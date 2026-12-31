# nextDNS Domain Manager: manual do utilizador

Existe uma versão em inglês em [manual.md](manual.md). As imagens usam domínios fictícios.

## O que faz e como funciona
A ferramenta lê domínios dos ficheiros de texto próprios e de listas externas, junta-os, remove duplicados e tudo o que não seja um domínio, e atualiza a lista de permissão e a lista de bloqueio de um perfil do NextDNS através da API do NextDNS. Corre no computador e comunica apenas com a API do NextDNS e com os endereços de listas definidos. A chave da API e o identificador do perfil são lidos de variáveis de ambiente. A chave nunca é escrita num ficheiro.

## Antes de começar
- Python 3.
- Uma chave da API, disponível na página da conta do NextDNS.
- O identificador do perfil, apresentado na página **Setup** do perfil (também aparece no endereço do navegador, `my.nextdns.io/<identificador>/setup`).

Definem-se como variáveis de ambiente: `NEXTDNS_API_KEY` e `NEXTDNS_PROFILE_ID`.

## Os ficheiros
| Ficheiro | Conteúdo |
|---|---|
| `00allowdomains.txt` | Domínios a permitir, um por linha |
| `00blockdomains.txt` | Domínios a bloquear, um por linha |
| `01allowlists.txt` | Endereços de listas externas de permissão |
| `01blocklists.txt` | Endereços de listas externas de bloqueio |
| `02nativeblocklists.txt` | Identificadores das listas de bloqueio nativas do NextDNS a ativar, um por linha |

![Os dois ficheiros de domínios](screenshots/input.png)

Notas:
- Nos ficheiros de listas só são usadas as linhas que começam por `https://`. Um `#` à frente de um endereço desativa-o.
- Deve usar-se o endereço direto da lista, e não a página web que a mostra.
- As entradas da lista de permissão sobrepõem-se a todo o bloqueio do NextDNS, incluindo as funções de segurança, pelo que convém rever uma lista antes de a ativar.
- Os domínios são mantidos como escritos, em minúsculas e sem repetições. São compreendidos os formatos hosts, simples, adblock (`||domínio^`), dnsmasq e unbound. As exceções adblock (`@@`) e os endereços IP são ignorados.

## Execução
`python main.py --dry-run` constrói as listas juntas e não envia nada. `python main.py` envia-as também. Com `--debug` fica registado cada pedido.

![Uma execução de teste](screenshots/dry-run.png)

O resultado são dois ficheiros, `merged_allowed_domains.txt` e `merged_blocked_domains.txt`. A ferramenta termina com o código 1 se alguma alteração não foi aplicada.

## Limites do NextDNS e como as listas são enviadas
- No máximo **5000 entradas** na lista de permissão e na de bloqueio, e no máximo **60 alterações por minuto** por perfil.
- Cada lista segue num **único pedido**, e não um por domínio. Não se envia nada quando o perfil já corresponde.
- Uma entrada cobre todos os subdomínios, pelo que `ads.example.com` é descartado quando `example.com` está na lista.
- Ao atingir o limite, os domínios são usados por ordem de prioridade: primeiro o ficheiro `00`, depois cada lista pela ordem do ficheiro `01`. O registo indica quantos ficaram de fora.
- Por defeito, as entradas já existentes no perfil (também as acrescentadas à mão na aplicação do NextDNS) são mantidas. Com `--replace`, as listas passam a corresponder exatamente às fontes, e os domínios que já não constam delas são removidos. Se uma fonte falta, não descarrega ou está vazia, essa lista não é substituída.

## Listas de bloqueio nativas
As listas grandes não cabem na lista de bloqueio. O NextDNS disponibiliza muitas delas como listas nativas, sem limite de tamanho. `python main.py --list-native-blocklists` mostra os identificadores. Colocam-se em `02nativeblocklists.txt`; a ferramenta ativa-as e nunca desativa nenhuma.

## Privacidade
Nada é recolhido. A chave da API nunca é escrita num ficheiro. Cada execução escreve um ficheiro de registo junto ao programa, onde o identificador do perfil pode aparecer como parte dos endereços dos pedidos. As únicas ligações são à API do NextDNS e aos endereços de listas definidos nos ficheiros.

## Licença

Utilização pessoal gratuita. Não é permitida utilização comercial, cópia nem engenharia inversa. Ver [LICENSE](../LICENSE).
