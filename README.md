# OpenShark

Painel Windows para Attack Shark R1, X6 e X11. Reúne bateria wireless na bandeja, aviso em 10%, DPI, polling, remapeamento, sensor, energia, perfis e biblioteca local de macros.

## Abrir

Execute `OpenShark/dist/OpenShark.exe` ou `Start OpenShark.bat`. Para usar o código fonte:

```powershell
python -m pip install -r requirements.txt
python OpenShark/main.py
```

Para reconstruir o executável portátil:

```powershell
python -m pip install pyinstaller
./build.ps1
```

## Uso

1. Conecte o dongle 2,4 GHz ou o cabo USB. A bateria aparece nos dois modos.
2. O modelo é detectado automaticamente. Para receptores R1/X6 que compartilham identificadores, conecte o cabo uma vez: o app lembra a identidade do receptor neste PC.
3. Edite DPI, botões, sensor ou energia e clique em **Aplicar**. O rodapé só informa sucesso quando o receptor confirmar o relatório HID.
4. Use **Perfis** para criar, renomear, importar, exportar e aplicar conjuntos de ajustes. Os perfis ficam em `%LOCALAPPDATA%\OpenShark\profiles.json`.

O dongle não oferece leitura confiável das configurações atuais no R1/X6. Ao abrir o OpenShark, os valores apresentados vêm do perfil local; o app não envia ajustes automaticamente. Aplicar um relatório de DPI ou botões envia o mapa completo dessa seção, inclusive campos que não foram editados.

## Compatibilidade e validação

| Função | R1 | X6 | X11 |
| --- | --- | --- | --- |
| Bateria | Testada no R1 físico, wireless e pelo cabo | Decodificador com fonte pública | Decodificador com fonte pública |
| Polling 125/250/500/1000 Hz | Comando e ACK testados no R1 | Protocolo documentado | Protocolo documentado |
| DPI, estágio ativo, ripple, angle snap | Comando e ACK de DPI testados no R1 | Codificação X6 documentada | Codificação X11 documentada |
| Botões | Protocolo de família documentado; sem teste físico R1 | Capturas públicas X6 | Código e capturas públicas X11 |
| Energia e resposta dos botões | Codificação R1 documentada; sem teste físico | Capturas públicas X6 | Código público X11; sem teste físico |
| Macros | Edição e armazenamento local | Edição e armazenamento local | Edição e armazenamento local |

**ACK confirma que o dongle aceitou o pacote**, não mede o efeito físico de cada ajuste. No X6 e X11, a comunicação real ainda precisa ser testada com esses mouses. A biblioteca de macros ainda não grava macros no firmware; a interface indica isso. Outras linhas Attack Shark exigem identificação e protocolo próprios antes de receber controles de escrita.

No Windows, a presença do receptor `1D57:FA60` não significa que o mouse está em modo wireless. Quando o R1 está ligado pelo cabo (`1D57:FA61`), o painel mostra a porcentagem e Carregando. A aplicação procura a interface HID de comandos do mesmo fabricante; se o dispositivo não a expuser pelo cabo, use o receptor 2,4 GHz para alterar configurações. O botão físico 6 atualiza o estágio de DPI destacado no painel. Sem nenhuma leitura, a bateria mostra `—`.

## Fontes do protocolo

- [R1: driver Odin com reports 04/05/06](https://github.com/xb-bx/attack-shark-r1-driver)
- [X6: capturas e documentação do receptor](https://github.com/blak0p/attack-shark-linux/blob/main/docs/protocol-captures.md)
- [X11: codificadores e documentação](https://github.com/HarukaYamamoto0/attack-shark-x11-driver)

A tabela PAW3311 usada no DPI do X11 é derivada de código MIT; veja [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md). As fotos dos mouses em `OpenShark/assets/mice` são imagens de produto da Attack Shark, usadas só para identificar cada modelo; os direitos são da marca. O logotipo oficial é opcional: o `build.ps1` só o inclui quando encontra `Attack Shark Software\res\skins` ao lado dele. O OpenShark não é afiliado à Attack Shark.

## Atualizações

Em Configurações, use Verificar atualizações. O app consulta as releases públicas de GuelBDev/OpenShark, baixa OpenShark.exe e verifica o SHA-256 antes de instalar. A versão anterior é preservada como OpenShark.exe.bak.

O Windows controla a área visível da bandeja: ative OpenShark.exe nas configurações da barra ou arraste o ícone para fora da seta.

## Bateria em tempo real (v0.7.0)

O número da bateria fica no ícone da bandeja, no canto direito da barra de tarefas, e é atualizado a cada leitura, inclusive com o cabo conectado. Passe o mouse sobre o ícone para ver o tempo restante.

- **X11** informa a porcentagem exata, de 1 em 1%.
- **R1 e X6** só informam a bateria de 10 em 10%. Entre duas leituras, o OpenShark **calcula** o valor de 1 em 1% e marca com `≈`. No teste com um R1, o nível informado ficou parado enquanto o cabo estava conectado; durante a carga, o valor avança pelo tempo e é corrigido na primeira leitura sem fio.
- **Duração média**, **recarga média** e **tempo restante** começam com os dados anunciados pelo fabricante, marcados com `≈`: R1 65 h de uso e 2 h de carga; X11 65 h e 2,5 h; X6 200 h e 2,5 h (ponto médio de 2 a 3 h). Depois que o app acompanha um nível completo, passam a usar a média medida no seu mouse. O tempo com o PC desligado não conta. O histórico fica em `%LOCALAPPDATA%\OpenShark\battery.json`.

## Avisos na tela (v0.7.0)

Ao trocar o DPI pelo botão do mouse, um aviso mostra o DPI e o estágio. Outro aviso mostra a bateria a cada 10% (ou 5%) perdidos. Os dois são configuráveis em Configurações.

Os avisos nunca recebem foco nem cliques. Se houver um jogo ou app em tela cheia, o aviso vai para outro monitor livre; sem outro monitor, ou com um jogo em tela cheia exclusiva, ele não aparece. O DPI mostrado é o do perfil salvo no OpenShark: se o mouse foi configurado por outro programa, clique uma vez em **Aplicar DPI ao mouse**.

## Interface 0.4.0

A interface principal usa Qt/PySide6 6.8.3: painéis com gradientes reais, bordas iluminadas, marcadores laranja, controles alinhados e uma visualização 2D com o mouse no centro. Bateria, carregamento USB, estágio de DPI físico e atualizações continuam integrados ao monitor HID.

O código das telas está em `OpenShark/qt_ui.py`. Qt/PySide6 usa a opção LGPLv3; os textos das licenças ficam em `OpenShark/assets/licenses`. Para reconstruir com bibliotecas compatíveis modificadas, altere a dependência em `requirements.txt`, instale-a e execute `build.ps1`.
## Instalador Windows

O instalador oficial está disponível em [Releases](https://github.com/GuelBDev/OpenShark/releases/latest).
Para gerar uma nova versão localmente, primeiro execute `build.ps1` na pasta do aplicativo e depois compile `installer.iss` com o Inno Setup 6 (`ISCC.exe installer.iss`). O instalador resultante será criado em `dist/OpenShark-Setup-<versão>.exe`.

