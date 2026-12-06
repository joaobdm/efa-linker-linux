# EFA Linker Manager

[![US flag](assets/flags/us.png) English](README.md) · [![Bandeira do Brasil](assets/flags/br.png) Português](README.pt-BR.md)

Gerencie jogos e saves de Game Boy Advance no **EFA-Linker Simple 512** via USB. O aplicativo roda no Linux e no Windows e inclui o firmware USB e o menu de jogos do GBA. Também é possível abrir um backup da flash e extrair jogos e saves sem conectar o cartucho.

[Baixar a versão mais recente](https://github.com/joaobdm/efa-linker-manager/releases/latest)

- [Requisitos e instalação](#requisitos-e-instalação)
- [Interface do aplicativo](#interface-do-aplicativo)
- [Transferência de jogos e saves](#transferência-de-jogos-e-saves)
- [Menu do GBA e recuperação](#menu-do-gba-e-recuperação)
- [Solução de problemas](#solução-de-problemas)
- [Desenvolvimento e diagnóstico](#desenvolvimento-e-diagnóstico)

## Requisitos e instalação

O modelo compatível é o **EFA-Linker Simple 512**, com **512 Mbit (64 MiB) de flash** para jogos e **512 KiB de SRAM** para saves. A configuração e as transferências via USB foram testadas no Fedora, e o menu foi testado em um GBA físico. O pacote do Windows e seu auxiliar de instalação passaram pelos testes de execução em Wine. A instalação do WinUSB e as transferências no Windows ainda precisam ser verificadas com um cartucho físico.

<img src="docs/images/efa-linker-simple-512.jpg" width="360" alt="Cartucho roxo translúcido EFA-Linker Simple com etiqueta de 512 Mb para GBA e GBA SP">

A [página de releases](https://github.com/joaobdm/efa-linker-manager/releases/latest) oferece um AppImage para Linux x86-64, um executável portátil para Windows x86-64, a regra de acesso USB do Linux e o arquivo `SHA256SUMS` para conferir os downloads. Os dois pacotes incluem o firmware e o menu do projeto.

### AppImage no Linux

1. Baixe o `.AppImage`, torne-o executável com `chmod +x EFA-Linker-Manager-*-linux-x86_64.AppImage` e abra-o na sessão gráfica. Se o FUSE estiver indisponível, execute-o com `--appimage-extract-and-run`.
2. Conecte o cartucho e clique em **Conectar**. Se o aplicativo oferecer **Configurar USB**, autorize a alteração no diálogo do sistema. O aplicativo instala a regra udev, aplica a regra aos dispositivos compatíveis e tenta conectar novamente.

Caso o ambiente gráfico não tenha um agente de autenticação do Polkit, ou se estiver usando a v0.1.0, baixe o arquivo `70-efa-linker.rules` e rode os comandos abaixo no terminal. Em seguida, reconecte o cartucho.

```sh
sudo install -m 0644 70-efa-linker.rules /etc/udev/rules.d/70-efa-linker.rules
sudo udevadm control --reload-rules
```

### Executável portátil no Windows

1. Baixe o `.exe`, coloque-o em uma pasta em que você possa gravar arquivos e abra-o diretamente. O aplicativo guarda o idioma e os backups automáticos na pasta `EFA Linker Manager Data`, ao lado do executável.
2. Conecte o cartucho e clique em **Conectar**. Se o aplicativo oferecer **Configurar USB**, autorize a alteração no diálogo do Windows. O auxiliar incluído configura o WinUSB para a inicialização (`04b4:6473`) e para o firmware em execução (`0548:1007`). O aplicativo tenta conectar novamente ao concluir.

Na v0.1.0 e ao executar diretamente do código-fonte, use o Zadig para instalar o **WinUSB** em `04b4:6473`. Clique em **Conectar** para carregar o firmware, mantenha o cabo conectado e instale o WinUSB para o novo ID `0548:1007`. Depois, clique novamente em **Conectar**. [Zadig](https://zadig.akeo.ie/) · [libusb no Windows](https://github.com/libusb/libusb/wiki/Windows)

### Primeira conexão

Retire o cartucho do GBA, conecte-o ao computador e clique em **Conectar**. Se houver mais de um cartucho compatível, escolha pela porta USB. O aplicativo carrega o firmware incluído na RAM do chip Cypress quando necessário e lê a lista de jogos. O LED fica **verde** em repouso e **vermelho** durante a leitura ou gravação de jogos, saves ou do menu.

## Interface do aplicativo

![EFA Linker Manager com a lista de jogos do cartucho, os controles de save do jogo selecionado e a barra de armazenamento](docs/images/efa-linker-manager.png)

### Barra superior e status

| Controle | O que faz |
| --- | --- |
| **Conectar** | Procura o cartucho no USB e carrega a lista de jogos. Com o cartucho aberto, use **Reconectar cartucho** em **Avançado** para procurar novamente. |
| **Cartucho conectado** / **Modo de leitura** | Indica se você está gerenciando um cartucho físico ou consultando uma imagem local ou a demonstração. |
| **🇺🇸 English / 🇧🇷 Português** | Troca o idioma do aplicativo. O padrão é inglês, e a escolha fica salva. |
| Status e barra de progresso | Mostram a operação atual ou o resultado da última operação. Durante uma tarefa, os controles de transferência ficam desabilitados. Aguarde o resultado antes de retirar o cabo. |
| Barra de armazenamento | No canto inferior direito, mostra o espaço usado, a capacidade total da flash e a porcentagem de uso do cartucho conectado. O cálculo inclui o espaço reservado para o menu do GBA. |

### Aba Jogos

O lado esquerdo mostra os jogos na ordem em que estão no cartucho. Ao selecionar um jogo, o painel **Save do jogo** aparece à direita. O envio e a remoção exigem um cartucho conectado por USB com acesso à escrita e um menu legível.

| Controle | O que faz |
| --- | --- |
| **Enviar jogo…** | Envia um arquivo `.gba` ou um ZIP com um único `.gba`. O jogo entra no fim da lista. Também é possível arrastar o arquivo para a aba **Jogos**. |
| **Baixar jogo…** | Copia o jogo selecionado para o computador como arquivo `.gba`. Também funciona com uma imagem local da flash. |
| **Renomear jogo…** | Muda o nome exibido no aplicativo e em menus compatíveis do GBA. O jogo e o save continuam no mesmo lugar. Os próximos downloads do jogo e do save sugerem o novo nome. |
| **Remover jogo…** | Remove o jogo selecionado e seu save após confirmação. O aplicativo salva uma cópia dos dados afetados e mantém os outros jogos e saves em ordem. Novos envios podem aproveitar o espaço liberado. |

O nome do jogo pode ter até 31 caracteres com letras, números, espaços, hífens e pontos. O aplicativo retira os acentos e usa maiúsculas para o menu do GBA.

### Painel Save do jogo

O painel acompanha o jogo selecionado. Se ele não tem espaço reservado para saves, aparece a mensagem **Este jogo não tem save.** Ao abrir uma imagem local da flash, vincule o backup correspondente da SRAM para baixar saves.

| Controle | O que faz |
| --- | --- |
| **Baixar save…** | Copia apenas o progresso salvo desse jogo para um arquivo `.sav`. |
| **Enviar save…** | Substitui o save do jogo selecionado pelo arquivo `.sav` ou `.srm`, após confirmação. Você também pode arrastar o save para a aba **Jogos** com esse jogo selecionado. |
| **Remover save…** | Apaga o progresso salvo do jogo selecionado após confirmação. O jogo continua instalado. |

### Aba Avançado

| Controle | O que faz |
| --- | --- |
| **Abrir imagem da flash…** | Abre um arquivo local `.bin` ou `.img` em modo de leitura. Você pode baixar os jogos se a imagem contiver um menu legível e os jogos da lista. |
| **Vincular backup de SRAM…** | Associa à imagem da flash o backup correspondente de **512 KiB** de SRAM (`.bin` ou `.sav`) para permitir o download de saves individuais. |
| **Atualizar lista** | Relê os jogos do cartucho ou da imagem em uso. |
| **Backup de todos os saves…** | Salva os 512 KiB de SRAM em um único arquivo `.bin`. O aplicativo compara duas leituras e informa o hash SHA-256 do arquivo no registro. |
| **Abrir pasta de backups** | Abre a pasta que guarda as cópias automáticas feitas antes de gravações, recuperações e resets. |
| **Reconectar cartucho** | Procura o cartucho novamente e recarrega a lista. Use depois de reconectar o cabo USB se o aplicativo ainda mostra um cartucho conectado. |
| **Configurar USB…** | Abre manualmente o assistente de configuração USB quando disponível. O assistente pede autorização de administrador e tenta conectar de novo. |
| **Instalar menu no GBA…** | Instala ou atualiza o menu do projeto que aparece no console. O aplicativo verifica o formato dos dados do cartucho e mantém os jogos e saves atuais. |
| **Corrigir nomes no GBA** | Preenche nomes em branco em menus compatíveis usando os títulos dos cabeçalhos das ROMs. Os nomes existentes são preservados. |
| **Restaurar menu do GBA de um backup…** | Usa um menu de backup compatível e reconstrói a lista com os jogos que estão hoje no cartucho. |
| **Apagar tudo e reinstalar o menu…** | Cria um backup completo e verificado, apaga todos os jogos e saves e instala um menu vazio. |
| Detalhes da seleção | Mostra o código do jogo, o tamanho e a posição da ROM na flash e o tamanho e a posição do save na SRAM. |
| **Registro de operações** | Mostra as etapas recentes, os caminhos dos backups, o resultado das verificações e os detalhes dos erros. |

## Transferência de jogos e saves

Para levar um save de um emulador como o mGBA ao cartucho, primeiro envie o jogo. Em seguida, selecione-o e use **Enviar save…** com o arquivo do mesmo jogo e versão. Para levar o save de volta ao emulador, use **Baixar save…** no mesmo painel.

- **Jogos** podem ter até 32 MiB cada. O cartucho comporta até 64 jogos, de acordo com o espaço disponível na flash e na SRAM. O aplicativo aceita ROMs sem tipo de save detectado, com SRAM ou com EEPROM identificável. ROMs com save Flash detectado são recusadas.
- **Saves** normalmente precisam ter o tamanho reservado para o jogo. O aplicativo também aceita saves de 512 bytes para jogos identificados com EEPROM. Um arquivo maior pode ser aceito se os bytes excedentes forem preenchimento uniforme com `00` ou `FF` e o arquivo couber na SRAM.
- **Espaço livre** é reaproveitado automaticamente no envio. Se houver dados antigos em setores que o jogo novo precisa ocupar, o aplicativo salva uma cópia desses setores antes de reutilizá-los e preserva os dados dos jogos vizinhos.

## Menu do GBA e recuperação

### Instalar e usar o menu

O firmware USB e o menu do GBA têm funções diferentes. O firmware USB roda na RAM do Cypress e é carregado de novo depois que o cartucho perde a alimentação via USB. O menu do GBA fica na flash e continua instalado quando você leva o cartucho ao console. Os dois são compilados a partir do [código do firmware](firmware/).

1. Conecte o cartucho e escolha **Avançado** → **Instalar menu no GBA…** para instalar ou atualizar o menu.
2. Confirme e aguarde a mensagem de conclusão. O aplicativo faz backup do setor da flash afetado e da SRAM e verifica o menu gravado, os dados vizinhos e os saves. Os nomes existentes em menus compatíveis são preservados.
3. Desconecte o USB e ligue o GBA com o cartucho inserido. Use **↑ / ↓** para navegar. A lista mostra até dez jogos por vez e rola à medida que você navega. Aperte **A** ou **START** para abrir o jogo selecionado. O menu lista e abre jogos gravados nas duas metades da flash.

Em um cartucho apagado, o envio do primeiro jogo pode inicializar o menu usando o cabeçalho de inicialização do próprio jogo. O envio e a remoção de jogos atualizam a tabela de nomes em menus compatíveis.

### Recuperar o menu ou recomeçar

Se os nomes estiverem em branco no GBA e a lista estiver correta no computador, comece por **Corrigir nomes no GBA**. Se uma versão anterior do menu do projeto deixou de mostrar jogos na segunda metade da flash, use **Instalar menu no GBA…** para atualizá-la.

A recuperação e o reset ficam disponíveis quando a conexão USB funciona, mesmo que a lista de jogos esteja ilegível. **Restaurar menu do GBA de um backup…** recupera o menu a partir de um backup compatível do menu ou da flash e verifica as entradas dos jogos atuais antes de gravar. Se as entradas também estiverem danificadas, a operação para antes da gravação.

Use **Apagar tudo e reinstalar o menu…** quando quiser começar com o cartucho vazio. O reset pode levar vários minutos e gera um backup completo antes de apagar os dados. Esse backup contém `flash.bin`, `efa-sram.bin` e `SHA256SUMS`. O backup de recuperação do menu contém o setor afetado da flash e toda a SRAM. Nos dois casos, os arquivos são sincronizados com o disco e relidos para conferir os hashes.

Para extrair arquivos de um backup completo com menu legível, carregue o `flash.bin` com **Abrir imagem da flash…** e vincule o `efa-sram.bin` correspondente. Baixe os jogos e saves desejados para poder enviá-los ao cartucho individualmente.

## Solução de problemas

| Sintoma | O que verificar |
| --- | --- |
| O aplicativo não encontra o cartucho. | Confira a configuração do [Linux](#appimage-no-linux) ou do [Windows](#executável-portátil-no-windows). Reconecte o cabo, tente uma porta USB diretamente no computador e procure de novo. |
| A lista abre, mas os controles de envio e remoção estão desabilitados. | Confira a origem dos dados na barra superior. Imagens locais e a demonstração abrem em modo de leitura. No cartucho USB, um menu danificado também pode desabilitar esses controles. |
| O painel indica que o jogo não tem save. | Confira o tipo de save da ROM e se o jogo tem espaço reservado para ele. Se estiver usando uma imagem com espaço de save reservado para o jogo, vincule o backup de SRAM correspondente em **Avançado**. |
| Uma transferência parou após desconexão ou queda de energia. | Reconecte o cartucho, atualize a lista e confira o **Registro de operações** e a pasta indicada por **Abrir pasta de backups**. Uma gravação interrompida pode deixar um jogo, save ou menu incompleto. O aplicativo verifica as gravações e tenta restaurar os dados anteriores em algumas operações quando ainda consegue acessar o cartucho. Use os backups se precisar recuperar dados. |

## Desenvolvimento e diagnóstico

O código Python separa a interface, a comunicação USB, o gerenciamento de jogos e saves e a recuperação. A pasta de firmware contém o código-fonte e os arquivos compilados para o Cypress FX1 e o menu do GBA. [Interface](efa_manager.py) · [Comunicação USB](efa_usb.py) · [Jogos e saves](efa_library.py) · [Recuperação](efa_recovery.py) · [Firmware](firmware/)

### Executar a partir do código-fonte

Use Python 3.10 ou posterior e libusb 1.0 para acesso ao USB. A interface usa PySide6. No Windows, coloque uma `libusb-1.0.dll` com a mesma arquitetura do Python na pasta de `efa_manager.py`. [Downloads da libusb](https://github.com/libusb/libusb/releases)

```sh
python -m pip install -r requirements.txt
python efa_manager.py
```

| Opção de inicialização | O que faz |
| --- | --- |
| `--usb` | Procura o cartucho ao iniciar o aplicativo. |
| `--demo` | Abre a interface com dados de demonstração gerados pelo projeto para experimentar a interface e os controles de download. |
| `--image efa-flash.bin` | Abre uma imagem local da flash ao iniciar. O tamanho precisa ser múltiplo de 32 KiB e de até 64 MiB. |
| `--sram efa-sram.bin` | Vincula um backup de SRAM ao iniciar, quando usada com `--image`. |
| `--firmware` | Aceita o ZIP original do EFA Simple 1.0 ou o `efasinit.sys` como firmware USB alternativo para diagnóstico. |
| `--boot-menu` | Aceita o `EFABoot.bin` original ou o ZIP do EFA Simple 1.0 como fonte do menu no reset. |

### CLI de diagnóstico no Linux

A CLI usa o usbfs do Linux e o mesmo firmware USB incluído. Substitua a porta de exemplo pela exibida em `probe` ou `verify`. Para o comando de backup da SRAM, reconecte o cabo antes de rodar `sram`.

```sh
python3 efa.py probe
sudo python3 efa.py verify
sudo python3 efa.py list --port 5-4
sudo python3 efa.py export --port 5-4 ROMs
sudo python3 efa.py dump --port 5-4 efa-flash.bin
sudo python3 efa.py sram efa-sram.bin
```

Rode `python3 efa.py --help` para listar os comandos. Passe `--language pt-BR` antes do subcomando para usar a saída em português. O subcomando `test-write` faz parte do experimento inicial com o hardware.

### Protocolo e compilação

- O carregador grava e verifica a imagem FX1 incluída na RAM do Cypress antes de liberar o processador. O firmware do projeto informa a revisão USB `0102`, prepara o EP1 IN quando há uma resposta, limita as leituras USB a 16 KiB e confirma o término das gravações. [Referência técnica do EZ-USB](https://www.keil.com/dd/docs/datashts/cypress/fx2_trm.pdf#page=145)
- O aplicativo recompõe cada bloco lógico de 32 KiB da ROM a partir de quatro regiões de 8 KiB, verifica o ID `0089:8816` da flash Intel e relê os blocos gravados para conferi-los. [Datasheet Intel StrataFlash](https://datasheet.octopart.com/GE28F256L30B85-Intel-datasheet-180113508.pdf#page=74)
- A tabela de nomes do menu começa em `0x7800` e contém 64 entradas de 32 bytes. O menu incluído seleciona a página correta da ROM antes de ler o cabeçalho de cada jogo, incluindo os jogos gravados na segunda metade da flash.

Para recompilar o firmware e o menu, rode `make -B -C firmware` com SDCC, Clang, LLD e llvm-objcopy instalados. No Fedora, passe `SDCC=sdcc-sdcc`. O repositório já inclui os arquivos compilados para executar o aplicativo.

Rode `python -m unittest discover -s tests` para executar os testes automatizados, incluindo transferências e recuperação com um cartucho em memória. Para gerar os pacotes no Ubuntu 22.04 ou no Windows x64, instale as dependências de sistema do workflow e rode os comandos abaixo com Python 3.12. A compilação no Windows usa 7-Zip e MSBuild com as ferramentas de C++ do Visual Studio 2022. [Workflow de empacotamento](.github/workflows/package.yml)

```sh
python -m pip install -r packaging/requirements.txt
python packaging/build.py v0.1.1
```

Os arquivos versionados são criados em `dist/release/`. O Git ignora pacotes legados locais, ROMs, saves e dumps.

## Licença

O código do projeto usa a licença MIT. As releases incluem os avisos dos componentes distribuídos. [Licença MIT](LICENSE) · [Avisos de terceiros](packaging/THIRD_PARTY.md)

Os ícones das bandeiras estão em domínio público. [Flagpedia](https://flagpedia.net/download/icons)
