# EFA Linker Manager

[![en](https://img.shields.io/badge/lang-en-red.svg)](README.md)
[![pt-BR](https://img.shields.io/badge/lang-pt--BR-green.svg)](README.pt-BR.md)

Gerenciador de ROMs e saves do EFA-Linker Simple 512 para Linux e Windows.
A interface Qt usa o mesmo leitor para o cartucho USB e para imagens
locais da flash.

- Envia, baixa e remove jogos. Aceita `.gba` e `.zip` com um único jogo `.gba`.
- Envia, baixa e remove o save do jogo selecionado no painel lateral.
- Confere as gravações por releitura e salva backups antes de alterar a flash ou a SRAM.
- A aba **Avançado** reúne backups, detalhes técnicos e abertura de imagens locais.

O firmware USB incluído foi testado no Fedora com um EFA Simple 512.
O aplicativo fez um backup completo do cartucho, verificou gravações na
flash e na SRAM e restaurou as áreas de teste. O menu incluído foi instalado
preservando os jogos e saves existentes. No GBA, ele exibiu os cinco nomes e
abriu um jogo. O caminho USB do Windows aguarda validação com o cartucho.

## Baixar e executar

Baixe o AppImage para Linux ou o executável portátil para Windows nas [releases do GitHub](https://github.com/joaobdm/efa-linker-linux/releases/latest). Os dois pacotes são para x86-64 e incluem o firmware USB e o menu do GBA.

- **Linux**. Dê permissão de execução ao `.AppImage` e abra o arquivo. Se
  o FUSE estiver indisponível, execute o AppImage com
  `--appimage-extract-and-run`. Instale a regra `70-efa-linker.rules` da
  release uma vez para liberar o acesso ao USB.
- **Windows**. Abra o `.exe` diretamente. Para usar o cartucho físico,
  siga a configuração do WinUSB abaixo. O executável guarda o idioma e
  os backups na pasta `EFA Linker Manager Data`, ao lado do `.exe`.

## Executar a partir do código-fonte

Use Python 3.10 ou posterior com uma versão compatível do PySide6.
O aplicativo abre em inglês por padrão. Selecione **🇧🇷 Português** no
canto superior direito para mudar o idioma. A escolha fica salva.

```sh
python -m pip install -r requirements.txt
python efa_manager.py
```

Use `python efa_manager.py --usb` para procurar o cartucho ao abrir.
Use `python efa_manager.py --demo` para experimentar a interface com
dados fictícios. O comando abaixo abre backups existentes pelo terminal.

```sh
python efa_manager.py --image efa-flash.bin --sram efa-sram.bin
```

## Conectar o cartucho

Conecte o cartucho fora do GBA. O chip Cypress aparece inicialmente como
`04b4:6473` e volta como `0548:1007` quando recebe o firmware em RAM.

Clique em **Conectar** para carregar o firmware incluído na RAM do cartucho.
O firmware USB e o menu do GBA são compilados a partir do código em [`firmware/`](firmware/).
O aplicativo usa esses arquivos tanto para conectar quanto para recuperar ou
reinstalar o menu.

Para diagnóstico, `--firmware` aceita o ZIP original do EFA Simple 1.0
ou `efasinit.sys`, e `--boot-menu` aceita o menu original para o reset.

### Linux

Instale libusb 1.0. No Fedora com uma sessão de desktop local, a regra
abaixo permite o acesso ao USB pelo usuário da sessão.

```sh
sudo dnf install libusb1
sudo install -m 0644 70-efa-linker.rules /etc/udev/rules.d/70-efa-linker.rules
sudo udevadm control --reload-rules
```

Instale a regra atual ao atualizar de uma versão que usava o firmware legado.
Reconecte o cartucho para aplicar a regra e abra o programa na sua sessão.

### Windows

1. Ao executar pelo código-fonte, coloque `libusb-1.0.dll` da mesma
   arquitetura do Python ao lado de `efa_manager.py`. O `.exe` portátil
   já inclui libusb. [Releases do libusb](https://github.com/libusb/libusb/releases)
2. Com o cartucho conectado, use o Zadig para associar **WinUSB** ao
   dispositivo `04b4:6473`. Confira o VID/PID exibido antes de instalar.
   [Zadig](https://zadig.akeo.ie/) · [libusb no Windows](https://github.com/libusb/libusb/wiki/Windows)
3. Clique em **Conectar** no aplicativo para carregar o firmware no
   cartucho. Quando ele aparecer como `0548:1007`, confira o novo ID
   no Zadig e associe **WinUSB** a ele também. Clique em **Conectar**
   para abrir o cartucho já inicializado.

## Transferir ROMs e saves

Na aba **Jogos**, use **Enviar jogo…** ou arraste um `.gba` ou `.zip`
para a janela. O jogo entra no fim da lista. Selecione um jogo para
baixá-lo ou removê-lo e para abrir o painel de save. No painel, você
pode baixar, enviar ou remover o save do jogo selecionado. O envio
aceita arquivos `.sav` e `.srm`, inclusive por arraste.

**Remover jogo…** também remove seu save e libera espaço para novos
jogos. O aplicativo faz backups automaticamente e preserva os jogos
que ficam e os saves deles. O reaproveitamento de setores durante o
envio acontece automaticamente. Mantenha o cartucho conectado até o fim
da operação.

Em **Avançado**, você pode abrir a pasta de backups, consultar o registro
das operações, fazer o backup completo dos 512 KiB de SRAM ou abrir uma
imagem local para leitura. **Corrigir nomes no GBA** preenche nomes em
branco no menu original ou no menu incluído usando o título de cada jogo. A lista de
nomes é atualizada automaticamente ao enviar ou remover jogos.

O aplicativo aceita jogos de até 32 MiB sem save ou com SRAM ou EEPROM
identificável. Jogos que usam save Flash
precisam de um patch de compatibilidade ainda pendente.

## Instalar o menu do projeto

Este procedimento é para o **EFA-Linker Simple 512**. Clique em **Conectar**
para carregar o firmware USB incluído na RAM do Cypress. O aplicativo faz
isso a cada conexão USB. Em **Avançado**, selecione **Instalar menu no GBA…**
e confirme para gravar o menu incluído na flash do cartucho.

O aplicativo verifica um backup do setor afetado da flash e da SRAM, depois
instala e confere o menu. Ele preserva os jogos, os saves e os nomes que já
estavam nos menus compatíveis. Quando terminar, desconecte o cabo USB e
ligue o cartucho no GBA.
Use **Instalar menu no GBA…** novamente para atualizar uma cópia anterior
do menu do projeto.

O menu incluído reaproveita o cabeçalho de inicialização do GBA presente no
cartucho. Num cartucho apagado, o envio do primeiro jogo cria o menu com o
cabeçalho desse jogo.

## Recuperar o cartucho

As opções abaixo ficam em **Avançado** assim que o aplicativo consegue
conectar ao cartucho por USB. A lista de jogos pode estar ilegível.

- **Restaurar menu do GBA de um backup…** restaura um menu salvo e reconstrói
  a lista para os jogos e saves que estão no cartucho. Se a lista de jogos
  também estiver danificada, a operação é interrompida antes de gravar.
- **Apagar tudo e reinstalar o menu…** instala uma cópia vazia do menu incluído,
  apaga os jogos da flash e limpa a SRAM. Pode levar vários minutos.

Antes da escrita, a recuperação salva o setor do menu e a SRAM, ou toda a
flash e a SRAM no caso do reset. Os arquivos são sincronizados e relidos
para conferir os hashes. Os backups ficam em **Abrir pasta de backups**.
Se a lista original de jogos estava legível, abra o `flash.bin` do backup
como imagem local para extrair os jogos. Vincule o `efa-sram.bin`
correspondente para extrair os saves.

## CLI de diagnóstico no Linux

```sh
python3 efa.py probe
sudo python3 efa.py verify
sudo python3 efa.py list --port 5-4
sudo python3 efa.py export --port 5-4 ROMs
sudo python3 efa.py dump --port 5-4 efa-flash.bin
```

Use a porta exibida por `probe` ou `verify`. Para extrair a SRAM pela
CLI, reconecte o cabo e execute `sudo python3 efa.py sram efa-sram.bin`.
Os dois comandos também aceitam um arquivo de firmware legado como argumento opcional.
Para usar a saída da CLI em português, passe `--language pt-BR` antes do
subcomando. Use `python3 efa.py --language pt-BR probe` para listar os dispositivos.

A CLI usa usbfs e compartilha o firmware incluído com a interface.

## Protocolo

O carregador envia a imagem FX1 incluída à RAM do Cypress e confere a
escrita antes de liberar o processador. O firmware arma EP1 IN quando a
resposta está pronta, limita as leituras a 16 KiB e confirma quando uma
gravação termina.
[Manual técnico do EZ-USB](https://www.keil.com/dd/docs/datashts/cypress/fx2_trm.pdf#page=145)

O LED do cartucho fica verde em repouso e vermelho durante leituras e
gravações de jogos, saves e menu. O firmware em RAM mantém a cor definida
pelos comandos originais do LED ao acionar o barramento da flash.
Se o cartucho já estava conectado ao atualizar o aplicativo, reconecte
o cabo para carregar o novo firmware.

A ROM é organizada em blocos lógicos de 32 KiB, reordenados a partir de
quatro regiões de 8 KiB. A capacidade nominal do modelo é de 512 Mbit de
flash e 512 KiB de SRAM. A interface marca o firmware ajustado com a
revisão USB `0102` para identificá-lo quando o chip reaparece no USB.

Os menus do GBA exibem os nomes a partir de uma tabela em `0x7800` com
64 entradas de 32 bytes, na ordem dos jogos. O aplicativo preserva nomes
existentes e faz backup da região antes de gravar a tabela.
O menu incluído mapeia a página inicial de cada jogo para ler seu cabeçalho,
inclusive para os jogos na segunda metade da flash.

O comando Linux `test-write` serve para o experimento original de
laboratório. A gravação da interface confere a identificação
Intel `0089:8816` e verifica cada bloco por releitura.
[Manual da Intel StrataFlash](https://datasheet.octopart.com/GE28F256L30B85-Intel-datasheet-180113508.pdf#page=74)

## Publicação

O código do projeto usa a [licença MIT](LICENSE). Os pacotes incluem os
[avisos dos componentes distribuídos](packaging/THIRD_PARTY.md).

O repositório deve conter o código, a documentação e as regras USB.
O Git ignora `firmware-local/`, pacotes legados, ROMs, saves e dumps.
O modo de demonstração usa dados fictícios gerados pelo código.

Para recompilar os arquivos incluídos, rode `make -B -C firmware` com
SDCC, Clang, LLD e llvm-objcopy instalados. No Fedora, passe `SDCC=sdcc-sdcc`.
Para executar o aplicativo, os arquivos já compilados estão em `firmware/`.

Execute `python -m unittest discover -s tests` para testar a transferência
e a recuperação de falhas com um cartucho em memória.

Para recompilar um pacote no Ubuntu 22.04 ou no Windows x64, instale as
dependências de sistema descritas no [workflow de empacotamento](.github/workflows/package.yml)
e rode os comandos abaixo com Python 3.12. A compilação no Windows usa 7-Zip.

```sh
python -m pip install -r packaging/requirements.txt
python packaging/build.py v0.1.0
```

Os arquivos versionados são criados em `dist/release/`.

Ícones das bandeiras em domínio público. [Flagpedia](https://flagpedia.net/download/icons)
