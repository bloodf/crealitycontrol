# Creality Control

[English](README.md) · Português brasileiro

Acompanhe a impressão no OrcaSlicer pela rede local, com Creality LAN ou Moonraker. Confira o trabalho, as temperaturas e, em firmwares Creality compatíveis, o CFS opcional.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/readme/crealitycontrol-hero-dark-pt-BR.png">
  <img src="assets/readme/crealitycontrol-hero-light-pt-BR.png" alt="Creality K1 Max e painel do Creality Control com dados de exemplo" width="100%">
</picture>

[Galeria](assets/orca-cloud) · [Cena editável do Blender](assets/source/k1max.blend)

Os testes automatizados cobrem o monitoramento, a confirmação de comandos e a integração com o Spooler. [Conte como foi o uso](https://github.com/bloodf/crealitycontrol/issues) e informe o modelo e a versão do firmware. Omita endereços, credenciais e arquivos pessoais. Confira a impressora pessoalmente antes de ativar os comandos.

[Instale o Creality Control pelo Orca Cloud](https://cloud.orcaslicer.com/p/5074c5e93708). No OrcaSlicer 2.5.4 ou posterior, abra **Plugins**, atualize a lista e ative o **Creality Control**.

## Como gerar e testar o plugin

Use Python 3.12, Node.js 24, npm e Google Chrome. No diretório do repositório, execute os comandos abaixo. Defina `CHROME_PATH` se o Chrome estiver em outro local.

```sh
cd ui
npm ci --ignore-scripts
npm run build
cd ..
python3 scripts/build.py
SPOOLER_SRC=/caminho/para/spooler-v0.48.5 python3 -m unittest discover -s tests -v
npm --prefix ui run test:page
```

`SPOOLER_SRC` aponta para uma cópia ou um `git archive` do [Spooler v0.48.5](https://github.com/bloodf/spooler/tree/v0.48.5) usado no teste conjunto. Sem ele, o teste falha. A CI baixa esse commit exato numa pasta separada.

No gerenciador de plugins do OrcaSlicer, escolha **Instalar plugin local** e selecione `dist/crealitycontrol_any.whl`. Ative o plugin e abra **Creality Control**. A soma de verificação fica em `dist/SHA256SUMS`. O pacote inclui a interface Vue e as licenças de terceiros. A execução usa a biblioteca padrão do Python e a API do OrcaSlicer.

Os testes automatizados exercitam os protocolos e a interface do OrcaSlicer com respostas simuladas. Consulte o [roteiro de configuração](docs/release.md).

## Conexão

1. Selecione **Adicionar impressora**. Para cadastrar outra máquina, abra **Configurações**. Informe o endereço IPv4 privado. **Use um nome único para cada impressora em todas as janelas e plugins do OrcaSlicer.** Nomes repetidos podem mostrar o carretel errado.
2. Selecione **Creality LAN** para o WebSocket local do firmware original, na porta 9999 por padrão. Escolha **Moonraker** para uma instalação local já configurada, normalmente na porta 7125. Informe a chave de API se o servidor exigir.
3. Selecione **Salvar impressora** e autorize a conexão local se o OrcaSlicer pedir. Em **Visão geral**, escolha uma impressora salva. O painel visível atualiza a cada cinco segundos. O painel mostra a idade da leitura e retira os dados ao vivo e os comandos após 30 segundos ou ao ocultar a aba. Se a leitura do estado falhar, confira a conexão e use **Atualizar**. Um erro na lista de arquivos não interrompe as atualizações.

Em **Configurações**, edite ou remova a impressora e escolha o idioma da página. A interface abre em português quando o OrcaSlicer usa português.

## Compatibilidade

| Conexão | Dados disponíveis |
|---|---|
| Creality LAN | Estado, arquivo, progresso, temperaturas do bico, da mesa e da câmara, código de erro e informações do CFS quando fornecidas pelo firmware. |
| Moonraker | Estado, arquivo, progresso e temperaturas do bico e da mesa pelo Klipper. |

Há relatos públicos do protocolo local na K1 e na K1 Max. K1C, K1 SE, Ender-3 V3, Hi e K2 dependem dos mesmos campos de WebSocket. Confira se o firmware fornece os campos WebSocket descritos acima. Alguns firmwares usam um protocolo diferente. O CFS pode aparecer pelo protocolo nativo ou pelo Moonraker com a extensão `box` do Klipper. Nesse segundo caso, a leitura reconhece somente os códigos de PLA e PETG da [captura pública da Creality Hi](docs/moonraker-cfs.md). A ilustração da K1 Max não indica suporte ao CFS.

- Consulte o tempo decorrido, as camadas, o diagnóstico e até 30 minutos de temperaturas. **Ler detalhes** consulta a identificação e o firmware.
- **Término previsto** mostra o horário local durante a impressão quando a impressora informa o tempo restante. A data aparece se o trabalho terminar em outro dia.
- Use **Carregar histórico** para pesquisar os últimos 50 trabalhos pelo nome do arquivo. O [histórico](docs/history.md) fica na memória e não permite reiniciar uma impressão.
- Use **Listar arquivos** para pesquisar até 200 arquivos G-code salvos. No Moonraker, **Detalhes do arquivo** pode mostrar fatiador, tempo estimado, camadas e consumo de filamento.
- Use **Ler filamentos do projeto** para ver todas as posições do CFS com material e cor RGB idênticos aos do projeto. Repita após mudar o projeto. A [leitura](docs/project.md) preserva os perfis e a atribuição dos slots.

Para usar **Capturar imagem**, configure a porta HTTP de uma câmera no mesmo endereço da impressora. A rota de imagem JPEG é `/?action=snapshot` na conexão nativa e `/webcam/?action=snapshot` no Moonraker. Alguns firmwares da família K1 usam a porta 8080. Ative **Atualizar imagens com o painel visível** para receber uma imagem a cada atualização bem-sucedida. Ocultar o painel ou trocar de trabalho desativa essa opção.

### Câmera ao vivo

Na conexão **Creality LAN** com firmware compatível, selecione **Iniciar vídeo ao vivo**. O WebRTC recebe o vídeo pela rede local e usa a porta 8000 para negociar a conexão com a impressora. A porta JPEG é independente. Ao iniciar, você compartilha dados da conexão local com a impressora. O plugin não pede acesso à câmera nem ao microfone do computador. Use **Ampliar 2×** no vídeo ou nas imagens e pressione Escape para voltar. Ocultar o painel ou trocar de impressora ou de trabalho encerra a transmissão.

Se a imagem não aparecer, feche outros visualizadores e confira o firmware, as permissões de rede e os codecs. Veja a [compatibilidade da câmera](docs/compatibility.md#local-video). A captura JPEG continua disponível nos equipamentos que a oferecem.

## Comandos e privacidade

Pausa, retomada e cancelamento começam desativados para cada impressora. Em **Configurações**, marque **Permitir comandos de impressão** apenas quando puder conferir a máquina. Confira a impressora e o trabalho antes de confirmar. O plugin exige uma identificação de início da impressão, que alguns firmwares omitem. A confirmação expira em 20 segundos ou ao ocultar a aba. A conexão nativa bloqueia a retomada quando há recuperação ou bloqueio do cartão SD.

O plugin confere novamente o cadastro da impressora, a permissão e o trabalho antes de enviar o comando, mas a impressão pode mudar durante a transmissão. Se a resposta for incerta, confira a impressora antes de tentar de novo. O plugin não inicia impressões, aquece, move eixos nem altera perfis.

## Aba Dispositivo e envio

O painel funciona de forma independente. Se você só precisa do painel, mantenha o método de envio atual.

Para usar a aba **Dispositivo** no OrcaSlicer 2.5.4, siga estas etapas.

1. Antes de ativar os agentes, selecione uma cópia do perfil e abra **Conexão**. Em **Impressora Física**, preencha **Nome do host, IP ou URL** com o IPv4 privado e a porta salvos no plugin (`IP:porta`). Use a porta salva, em geral `9999` para Creality LAN ou `7125` para Moonraker. Salve a cópia. Pule esta etapa se a impressora já estiver vinculada a este agente.
2. A opção **Preferências > Desenvolvedor > Recursos Experimentais > Usar agentes de impressora em vez de hosts de impressão** muda o envio para todas as impressoras, exceto as da Bambu Lab. Ative-a somente se quiser essa mudança.
3. Edite a cópia no modo avançado. Em **Informações básicas**, na seção **Avançado**, abra **Agente de Impressora** e escolha **Creality Control LAN**. Salve a cópia.
4. Selecione a impressora em **Dispositivo**. O OrcaSlicer pode mostrar o endereço no lugar do nome. Confira o IP e a porta no painel do plugin. Para desfazer o teste, volte ao perfil original e restaure a opção anterior em **Preferências**.

Veja o [guia do agente](docs/device.md#connect-a-saved-printer) para verificar o endereço, a porta e a conexão.

Use **Verificar sincronização** para comparar agente, IP e porta do perfil ativo com a impressora selecionada. A verificação não altera configurações nem executa a sincronização. O painel avisa sobre materiais ausentes ou conflitantes. Confira os perfis genéricos sugeridos antes de aplicá-los. O carretel externo aparece separado do CFS.

O agente informa os slots do CFS pela rede local ou pela extensão do Moonraker na Creality Hi para a [sincronização manual de filamentos](docs/device.md#filament-sync). Ao usar **Sincronizar lista de filamentos do AMS**, confira cada posição, cor e perfil antes de fatiar. O fatiador pode atribuir um perfil padrão a um slot vazio ou desconhecido.

Somente no **Moonraker**, ative **Permitir envio de G-code** para a impressora desejada em **Configurações**. Reinicie o OrcaSlicer e autorize a leitura dos arquivos temporários de fatiamento. **Enviar** grava a mesa escolhida com um nome novo em `gcodes`, sem iniciar nem enfileirar a impressão. Essa permissão independe dos comandos de pausa, retomada e cancelamento. Se o envio expirar ou for cancelado, confira a lista de arquivos antes de repetir. O envio pela conexão Creality LAN e o comando **Imprimir** continuam indisponíveis. Consulte a [comparação com outros plugins](docs/device.md) e os [limites por firmware](docs/compatibility.md).

## Carretéis do Spooler nas posições do CFS

Com o [Spooler](https://github.com/bloodf/spooler) aberto no mesmo OrcaSlicer, o painel do CFS mostra o número, o nome e os gramas restantes do carretel do Spoolman em cada posição física. No Spoolman, defina a **Localização** do carretel com o nome da impressora e a posição, como `Oficina K2 S1`. A unidade 1 usa S1 a S4, a 2 S5 a S8, a 3 S9 a S12 e a 4 S13 a S16. O nome da impressora deve ser único no Spoolman e em todas as janelas e plugins do OrcaSlicer. O Spooler não tem suporte próprio ao CFS. O carretel externo não é associado.

A associação é somente leitura e nunca usa cor ou material. Leituras antigas, ambíguas, parciais ou conflitantes ocultam o carretel, assim como uma família de material ou uma cor claramente diferente da leitura da posição. Com a aba Dispositivo, um carretel associado pode informar o perfil criado pelo Spooler quando o rótulo de impressora do Spooler traz exatamente o modelo e o diâmetro do bico do perfil ativo. Veja [Spooler spools in CFS positions](docs/spooler.md) para a configuração e os limites de hardware.

## Armazenamento local

Os dados ficam em `printers.json` no armazenamento privado do plugin, com permissão `0600` em sistemas POSIX. Se outra janela alterar as configurações primeiro, o painel recarrega os dados. Confira os novos valores e refaça a alteração. A chave de API do Moonraker nunca volta à página nem vai para a câmera. HTTP e WebSocket locais trafegam sem criptografia. Use uma rede de confiança. O plugin só aceita endereços IPv4 privados cadastrados manualmente e não usa DNS, descoberta de dispositivos ou redirecionamentos.

[Referências de protocolo e créditos](README.md#protocol-references)

## 🧩 Mais plugins do bloodf

| | Plugin | O que faz | |
|:-:|---|---|---|
| <img src="https://raw.githubusercontent.com/bloodf/orca_organizer/main/assets/orca-cloud/orca_organizer-tile.png" alt="Ícone do Organizer" width="40"> | 🧩 [Organizer](https://github.com/bloodf/orca_organizer) | Organize as peças pelo contorno real e encha a mesa com mais cópias. | [Instalar](https://cloud.orcaslicer.com/p/5bf381fd42d4) |
| <img src="https://raw.githubusercontent.com/bloodf/embedder/main/assets/orca-cloud/embedder-tile.png" alt="Ícone do Embedder" width="40"> | 🧲 [Embedder](https://github.com/bloodf/embedder) | Bolsos para ímãs e NFC, com a pausa na camada certa. | [Instalar](https://cloud.orcaslicer.com/p/58222d4f9e52) |
| <img src="https://raw.githubusercontent.com/bloodf/orca_print_calculator/main/assets/orca-cloud/orca_print_calculator-tile.png" alt="Ícone do Print Calculator" width="40"> | 💰 [Print Calculator](https://github.com/bloodf/orca_print_calculator) | Preço de cada mesa: filamento, energia, mão de obra, taxas e margem. | [Instalar](https://cloud.orcaslicer.com/p/521c07cf6de2) |
| <img src="https://raw.githubusercontent.com/bloodf/spooler/main/assets/orca-cloud/spooler-tile.png" alt="Ícone do Spooler" width="40"> | 🧵 [Spooler](https://github.com/bloodf/spooler) | Seu estoque do Spoolman dentro do OrcaSlicer, com o que resta em cada bobina. | [Instalar](https://cloud.orcaslicer.com/p/50c35dcbd6f3) |
| <img src="https://raw.githubusercontent.com/bloodf/kobracontrol/main/assets/orca-cloud/kobracontrol-tile.png" alt="Ícone do Kobra Control" width="40"> | 🟣 [Kobra Control](https://github.com/bloodf/kobracontrol) | Controle sua impressora Anycubic pelo OrcaSlicer, na rede local ou pela Anycubic Cloud. | [Instalar](https://cloud.orcaslicer.com/p/59c786285255) |
| <img src="https://raw.githubusercontent.com/bloodf/u1control/main/assets/orca-cloud/u1control-tile.png" alt="Ícone do U1 Control" width="40"> | 🔵 [U1 Control](https://github.com/bloodf/u1control) | Controle a Snapmaker U1 pelo OrcaSlicer: cabeças, câmera, arquivos. | [Instalar](https://cloud.orcaslicer.com/p/55b8c347d443) |
| <img src="https://raw.githubusercontent.com/bloodf/flashforgecontrol/main/assets/orca-cloud/flashforgecontrol-tile.png" alt="Ícone do Flashforge Control" width="40"> | 🟠 [Flashforge Control](https://github.com/bloodf/flashforgecontrol) | Acompanhe impressões, temperaturas e filamentos de uma Flashforge pela rede local. | [Instalar](https://cloud.orcaslicer.com/p/56f58e9e5a45) |
| <img src="assets/orca-cloud/crealitycontrol-tile.png" alt="Ícone do Creality Control" width="40"> | 🟢 **Creality Control** · você está aqui | Acompanhe impressões na Creality e confira o CFS em firmwares compatíveis. | |

Cada plugin funciona sozinho.

## Licença e autoria

GPL-3.0-only. [Licença](LICENSE) e [créditos de terceiros](NOTICE.md).

Ao redistribuir código, preserve os avisos exigidos pela licença. Identifique e date as alterações e forneça o código-fonte correspondente quando exigido. Isso também vale para adaptações com IA. Se a ideia inspirou um trabalho independente, agradeço o crédito “Inspirado no [Creality Control](https://github.com/bloodf/crealitycontrol), de bloodf”. O crédito por inspiração é voluntário. Veja [AGENTS.md](AGENTS.md).
