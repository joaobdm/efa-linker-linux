# EFA Linker Manager

Gerenciador de ROMs e saves do EFA-Linker Simple 512 para Linux e Windows.
A interface Qt usa o mesmo leitor para o cartucho USB e para imagens
locais da flash.

- Lista as ROMs do menu com código GBA, tamanho e espaço reservado na SRAM.
- Exporta ROMs, saves individuais e a imagem completa da SRAM.
- Compara duas leituras da SRAM antes de salvar um backup.
- Abre imagens da flash e permite vincular um backup de SRAM para consulta offline.

A inicialização e a listagem por libusb foram verificadas em um EFA
Simple 512 no Fedora. A exportação da ROM e da SRAM também foram
verificadas nesse cartucho pela CLI de diagnóstico. A interface gráfica
foi testada com imagens locais e um cartucho simulado. O USB no Windows,
a gravação de ROMs e a restauração de saves seguem pendentes de validação.

## Executar

Use Python 3.10 ou posterior com uma versão compatível do PySide6.

```sh
python -m pip install -r requirements.txt
python efa_manager.py
```

Use `python efa_manager.py --demo` para experimentar a interface com
dados fictícios. O comando abaixo abre backups existentes pelo terminal.

```sh
python efa_manager.py --image efa-flash.bin --sram efa-sram.bin
```

## Conectar o cartucho

Conecte o cartucho fora do GBA. O chip Cypress aparece inicialmente como
`04b4:6473` e volta como `0548:1007` quando recebe o firmware em RAM.
Em **Conectar USB**, selecione o ZIP do **EFA Simple 1.0**. O programa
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
   no Zadig e associe **WinUSB** a ele também. Clique em **Conectar USB**
   para abrir o cartucho já inicializado.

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

A ROM é organizada em blocos lógicos de 32 KiB, reordenados a partir de
quatro regiões de 8 KiB. A capacidade nominal do modelo é de 512 Mbit de
flash e 512 KiB de SRAM. A interface marca o firmware ajustado com a
revisão USB `0101` para identificá-lo após reconectar ao mesmo dispositivo.

O comando Linux `test-write` serve para o experimento original de
laboratório. A identificação da flash Intel `0089:8816` foi verificada
no dispositivo, mas a escrita ainda requer confirmação por releitura.
[Manual da Intel StrataFlash](https://datasheet.octopart.com/GE28F256L30B85-Intel-datasheet-180113508.pdf#page=74)

## Publicação

O repositório deve conter o código, a documentação e as regras USB.
Os pacotes legados, ROMs, saves e dumps são arquivos locais ignorados
pelo Git. O modo de demonstração usa dados fictícios gerados pelo código.
