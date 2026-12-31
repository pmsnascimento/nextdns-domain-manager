English: [README.md](README.md)

# nextDNS Domain Manager mantém as listas de domínios do NextDNS em ficheiros de texto

Uma ferramenta de linha de comandos que junta listas de domínios no computador e atualiza a lista de permissão e a lista de bloqueio de um perfil do NextDNS.

Linha de comandos · Primeiro um teste sem envio · Sem telemetria

## Capturas de ecrã

![Uma execução de teste, com domínios fictícios](docs/screenshots/dry-run.png)

![Os dois ficheiros de domínios, com domínios fictícios](docs/screenshots/input.png)

## O que resolve

Acrescentar domínios um a um na página do NextDNS é lento. Aqui, ficam em ficheiros de texto e listas públicas, e uma execução atualiza o perfil.

## Como funciona

1. Os domínios próprios ficam em `00allowdomains.txt` e `00blockdomains.txt`, um por linha.
2. Os endereços das listas públicas ficam em `01allowlists.txt` e `01blocklists.txt`.
3. As listas são juntas, passadas a minúsculas e sem repetições. Um subdomínio é descartado quando o domínio principal já consta.
4. Cada lista é enviada pela API do NextDNS num único pedido. Não se envia nada quando o perfil já corresponde.

## Funcionalidades

- **Teste sem envio** (dry run): constrói os ficheiros juntos sem alterar o perfil.
- **Formatos comuns**: hosts, simples, adblock, dnsmasq e unbound.
- **Listas nativas** do NextDNS que podem ser ativadas para listas grandes.
- **Seguro por defeito**: as entradas existentes são mantidas, exceto com `--replace`.
- **Limites do NextDNS** de 5000 entradas por lista e 60 alterações por minuto respeitados.
- **Código de saída** 1 quando uma alteração não foi aplicada.

## Privacidade e dados

As únicas ligações são à API do NextDNS e aos endereços de listas definidos. A chave da API e o identificador do perfil são lidos de variáveis de ambiente. A chave nunca é escrita num ficheiro; o identificador do perfil pode aparecer em ficheiros de registo locais. Sem telemetria.

## Obter

O programa não é distribuído publicamente. Manuais:

- [User manual (English)](docs/manual.md)
- [Manual em português](docs/manual.pt.md)

Para começar: `python main.py --dry-run` mostra o resultado antes de ser enviado.

## Licença

Utilização pessoal gratuita. Não é permitida utilização comercial, cópia nem engenharia inversa. Ver [LICENSE](LICENSE).

## Detalhes técnicos

Python · Requests · NextDNS API · Linha de comandos
