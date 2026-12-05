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

A interface foi validada por USB em um EFA Simple 512 com menu EFABoot
GBA no Fedora. Uma ROM de 8 MiB e um save SRAM de 32 KiB passaram pela
importação e exportação com comparação byte a byte. Também foi verificada
a remoção de um jogo seguida da releitura da ROM e do save que o sucediam.
O caminho USB do Windows aguarda validação com o cartucho.

## Executar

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
Em **Conectar**, selecione o ZIP do **EFA Simple 1.0**. O programa
valida o driver original dentro do pacote antes de extrair o firmware.
Os bytes do pacote ficam no computador de quem o baixou.
[Espelho do cliente EFA Simple 1.0](https://giltesa.com/2010/12/29/efa-extreme-flash-advance-drivers-y-software)

### Linux

Instale libusb 1.0. No Fedora com uma sessão de desktop local, a regra
abaixo permite o acesso ao USB pelo usuário da sessão.

```sh
sudo dnf install libusb1
sudo install -m 0644 70-efa-linker.rules /etc/udev/rules.d/70-efa-linker.rules
sudo udevadm control --reload-rules
```

Reconecte o cartucho para aplicar a regra e abra o programa na sua sessão.

### Windows

1. Instale o Python e o PySide6. Coloque `libusb-1.0.dll` da mesma
   arquitetura do Python ao lado de `efa_manager.py`. [Releases do libusb](https://github.com/libusb/libusb/releases)
2. Com o cartucho conectado, use o Zadig para associar **WinUSB** ao
   dispositivo `04b4:6473`. Confira o VID/PID exibido antes de instalar.
   [Zadig](https://zadig.akeo.ie/) · [libusb no Windows](https://github.com/libusb/libusb/wiki/Windows)
3. Abra o aplicativo, selecione o pacote Simple 1.0 e inicialize o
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
branco no menu EFABoot V1.0 usando o título de cada jogo. A lista de
nomes é atualizada automaticamente ao enviar ou remover jogos.

O aplicativo aceita jogos de até 32 MiB sem save ou com SRAM ou EEPROM
identificável. Jogos que usam save Flash
precisam de um patch de compatibilidade ainda pendente.

## Recuperar o cartucho

As opções abaixo ficam em **Avançado** assim que o aplicativo consegue
conectar ao cartucho por USB. A lista de jogos pode estar ilegível.

- **Recuperar menu do GBA…** lê um backup do EFABoot V1.0 deste cartucho.
  O aplicativo confere os cabeçalhos dos jogos atuais e recria seus nomes
  no menu. A regravação se limita ao menu, preservando os dados dos jogos
  e a SRAM. Se a lista de jogos também estiver danificada, a operação é
  interrompida antes de gravar.
- **Apagar tudo e reinstalar o menu…** usa o `EFABoot.bin` do ZIP EFA Simple
  1.0 para instalar um menu vazio. A operação apaga os jogos da flash e
  limpa a SRAM. Pode levar vários minutos.

Antes da escrita, a recuperação salva o setor do menu e a SRAM, ou toda a
flash e a SRAM no caso do reset. Os arquivos são sincronizados e relidos
para conferir os hashes. Os backups ficam em **Abrir pasta de backups**.
Se a lista original de jogos estava legível, abra o `flash.bin` do backup
como imagem local para extrair os jogos. Vincule o `efa-sram.bin`
correspondente para extrair os saves.

## CLI de diagnóstico no Linux

```sh
python3 efa.py probe
sudo python3 efa.py verify efasimple.zip
sudo python3 efa.py list --port 5-4
sudo python3 efa.py export --port 5-4 ROMs
sudo python3 efa.py dump --port 5-4 efa-flash.bin
```

Use a porta exibida por `probe` ou `verify`. Para extrair a SRAM pela
CLI, reconecte o cabo e execute `sudo python3 efa.py sram efasimple.zip efa-sram.bin`.
Para usar a saída da CLI em português, passe `--language pt-BR` antes do
subcomando. Use `python3 efa.py --language pt-BR probe` para listar os dispositivos.

O dump da flash e o backup da SRAM são arquivos distintos. A CLI usa
usbfs e mantém a revisão USB original do firmware. Reconecte o cabo ao
alternar entre a CLI de diagnóstico e a interface.

## Protocolo

O EFA Simple identificado por `04b4:6473` usa `efasinit.sys` do cliente
Simple 1.0. O cliente 2.6.2 usa outro firmware para o ID `04b4:8613`.
O carregador envia a imagem de 4.522 bytes do pacote Simple à RAM do
Cypress e confere a escrita antes de liberar o processador. O ajuste em
RAM arma EP1 IN após preencher a resposta e limita as leituras a 16 KiB.
[Manual técnico do EZ-USB](https://www.keil.com/dd/docs/datashts/cypress/fx2_trm.pdf#page=145)

O LED do cartucho fica verde em repouso e vermelho durante leituras e
gravações de jogos, saves e menu. O firmware em RAM mantém a cor definida
pelos comandos originais do LED ao acionar o barramento da flash.
Se o cartucho já estava conectado ao atualizar o aplicativo, reconecte
o cabo para carregar o novo firmware.

A ROM é organizada em blocos lógicos de 32 KiB, reordenados a partir de
quatro regiões de 8 KiB. A capacidade nominal do modelo é de 512 Mbit de
flash e 512 KiB de SRAM. A interface marca o firmware ajustado com a
revisão USB `0101` para identificá-lo quando o chip reaparece no USB.

O EFABoot V1.0 exibe os nomes a partir de uma tabela em `0x7800` com
64 entradas de 32 bytes, na ordem dos jogos. O aplicativo preserva nomes
existentes e faz backup da região antes de gravar a tabela.

O comando Linux `test-write` serve para o experimento original de
laboratório. A gravação da interface confere a identificação
Intel `0089:8816` e verifica cada bloco por releitura.
[Manual da Intel StrataFlash](https://datasheet.octopart.com/GE28F256L30B85-Intel-datasheet-180113508.pdf#page=74)

## Publicação

O repositório deve conter o código, a documentação e as regras USB.
Os pacotes legados, ROMs, saves e dumps são arquivos locais ignorados
pelo Git. O modo de demonstração usa dados fictícios gerados pelo código.

Execute `python -m unittest discover -s tests` para testar a transferência
e a recuperação de falhas com um cartucho em memória.

Ícones das bandeiras em domínio público. [Flagpedia](https://flagpedia.net/download/icons)
