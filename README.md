# gnome-hide-from-capture

Esconde janelas das transmissões de tela no GNOME: a janela continua na sua tela, mas quem
assiste à transmissão da tela inteira não a vê. É o equivalente do `WDA_EXCLUDEFROMCAPTURE` do
Windows, que o GNOME não tem.

Feito para o Ubuntu 24.04 (GNOME 46, mutter 46.2), na sessão **Wayland**.

## Como funciona

São duas peças:

1. **Patch no mutter** ([mutter/exclude-from-capture.patch](mutter/exclude-from-capture.patch)).
   O mutter é quem entrega a imagem para a transmissão. Normalmente ele copia a imagem que já
   desenhou para o monitor. Com o patch, enquanto existir uma janela marcada, ele desenha a tela
   uma segunda vez só para a transmissão, pulando as janelas marcadas. O custo é esse segundo
   desenho, e só enquanto alguém transmite.
2. **Extensão do GNOME Shell** ([extension/](extension/hide-from-capture@leandrodaf)). Decide
   quais janelas levam a marca: menu da janela, atalho e regras por app. O patch funciona sem
   ela para apps que se escondem sozinhos.

Menus, diálogos e dicas de uma janela marcada somem junto com ela.

## Como marcar uma janela

| Forma | Como |
| --- | --- |
| O próprio app (qualquer um) | chama `ExcludeClient` do serviço D-Bus `org.gnome.Mutter.CaptureExclusion`; veja [abaixo](#um-app-que-se-esconde-sozinho) |
| O próprio app (só X11) | põe na sua janela a propriedade `_MUTTER_EXCLUDE_FROM_CAPTURE` (CARDINAL) com valor 1 |
| Menu da janela | clique direito na barra de título, "Esconder das transmissões" |
| Atalho | `Super+Shift+H` esconde ou mostra a janela em foco |
| Regra por app | lista `hidden-apps` da extensão: classe da janela (WM_CLASS) ou id do app |
| Arquivo `.desktop` do app | `X-HideFromCapture=true` |

Marcar pela linha de comando uma janela X11 qualquer (clique nela depois de rodar):

```bash
xprop -f _MUTTER_EXCLUDE_FROM_CAPTURE 32c -set _MUTTER_EXCLUDE_FROM_CAPTURE 1
```

Editar a lista de apps sempre escondidos sem abrir as preferências:

```bash
gsettings --schemadir ~/.local/share/gnome-shell/extensions/hide-from-capture@leandrodaf/schemas set org.gnome.shell.extensions.hide-from-capture hidden-apps "['anno-copiloto']"
```

A tela de preferências da extensão precisa do pacote `gnome-shell-extension-prefs`.

## Um app que se esconde sozinho

O mutter com o patch oferece um serviço D-Bus na sessão, sem depender da extensão:

| | |
| --- | --- |
| Nome e interface | `org.gnome.Mutter.CaptureExclusion` |
| Objeto | `/org/gnome/Mutter/CaptureExclusion` |
| `ExcludeClient()` | esconde das transmissões **todas** as janelas do processo que chamou, inclusive as que ele abrir depois |
| `IncludeClient()` | desfaz |
| `Version` (u) | versão da interface, hoje 1 |
| `Effective` (b) | se esconder está valendo de verdade nesta sessão |

Regras de uso:

- Chame do **mesmo processo** que é dono das janelas. O mutter acha as janelas pelo PID de
  quem chamou, e esse PID vem do barramento, não do app.
- Chame **antes de abrir a primeira janela**: assim nem o primeiro quadro dela vai para a
  transmissão.
- **Mantenha a conexão aberta.** O pedido vale enquanto o app estiver no barramento; quando ele
  fecha ou cai, o pedido some junto.
- Olhe `Effective` antes de mostrar algo que não pode vazar. Ela é `false` na sessão X11, onde
  os programas leem a tela direto do servidor X e nada do que o mutter faça esconde a janela.
  Se o serviço nem existir, o mutter instalado não tem o patch (por exemplo, depois de uma
  atualização do Ubuntu).

Exemplo em Python (Gio), o mesmo que o teste usa:

```python
from gi.repository import Gio, GLib

SERVICE = "org.gnome.Mutter.CaptureExclusion"
PATH = "/org/gnome/Mutter/CaptureExclusion"

bus = Gio.bus_get_sync(Gio.BusType.SESSION)  # guarde: o pedido vive com a conexão


def hide_from_capture() -> bool:
    """Pede para sair das transmissões; devolve se isso está valendo."""
    try:
        bus.call_sync(SERVICE, PATH, SERVICE, "ExcludeClient",
                      None, None, Gio.DBusCallFlags.NONE, -1, None)
        effective = bus.call_sync(
            SERVICE, PATH, "org.freedesktop.DBus.Properties", "Get",
            GLib.Variant("(ss)", (SERVICE, "Effective")),
            None, Gio.DBusCallFlags.NONE, -1, None).unpack()[0]
    except GLib.Error:
        return False  # mutter sem o patch
    return effective
```

Exemplo em Rust com `zbus` (testado com a versão 6.8, que só tem API assíncrona):

```rust
use zbus::{Connection, Proxy};

const SERVICE: &str = "org.gnome.Mutter.CaptureExclusion";
const PATH: &str = "/org/gnome/Mutter/CaptureExclusion";

/// Asks mutter to leave this program out of screen casts. Returns the connection, which must
/// stay alive for as long as the program wants to be hidden, and whether hiding is in effect.
async fn hide_from_capture() -> zbus::Result<(Connection, bool)> {
    let connection = Connection::session().await?;
    let proxy = Proxy::new(&connection, SERVICE, PATH, SERVICE).await?;
    proxy.call_method("ExcludeClient", &()).await?;
    let effective: bool = proxy.get_property("Effective").await?;
    Ok((connection, effective))
}

// Sem runtime assíncrono próprio: zbus::block_on(hide_from_capture())
```

Com um mutter sem o patch, a chamada falha com `org.freedesktop.DBus.Error.ServiceUnknown`:
trate o erro como "não estou escondido".

Em Node ou Electron é a mesma chamada com uma biblioteca de D-Bus como `dbus-next` (esse
caminho não foi testado aqui), feita no processo principal do app, não no de renderização.

Limites:

- **Só janelas.** Notificações do sistema, o ícone no dock e o indicador de microfone são
  desenhados pelo GNOME e continuam na transmissão (veja a tabela mais abaixo).
- **Print Screen** continua mostrando a janela; `Effective` fala só de transmissões.
- **Flatpak e outros sandboxes:** o app fala com o barramento por um intermediário, então o
  PID que o mutter vê pode não ser o do app. Nesse caso use a regra da extensão ou o `.desktop`.
- Qualquer programa da sessão pode esconder as **próprias** janelas das transmissões, do mesmo
  jeito que já podia com a propriedade X11.

## Instalar

Compilar os pacotes do mutter (em container, não instala nada; leva uns 3 minutos depois da
primeira vez):

```bash
./mutter/build.sh
```

Testar de ponta a ponta em container, sem tocar no sistema:

```bash
./tests/run.sh
```

Instalar os pacotes e a extensão (pede a senha do sudo):

```bash
./install.sh
```

Depois, sair da sessão e entrar escolhendo **"Ubuntu on Wayland"** na engrenagem da tela de
login.

Voltar ao mutter original do Ubuntu e remover a extensão:

```bash
./restore.sh
```

## O que é escondido e o que não é

| Captura | Janela marcada |
| --- | --- |
| Transmissão da tela inteira (Meet, Discord, Zoom, OBS, área de trabalho remota) | fica de fora |
| Gravação de tela do próprio GNOME (tela ou área) | fica de fora |
| Transmissão de uma janela só | sem mudança: aparece só a janela escolhida |
| Captura de tela (Print Screen) | **aparece**: as capturas de imagem não foram alteradas |
| Qualquer captura na sessão **X11** que não passe pelo GNOME (navegador, Discord) | **aparece**: no X11 o programa lê a tela direto do servidor X |
| Monitor virtual (tela estendida por rede) | **aparece** |

Só **janelas** são escondidas. O que o próprio GNOME desenha por causa do programa continua na
transmissão: as notificações dele, o ícone na barra superior e no dock, o indicador de
microfone em uso e o nome dele no Alt+Tab. Um programa que precisa passar despercebido deve
evitar notificações do sistema e mostrar seus avisos na própria janela.

## Manutenção

Uma atualização do Ubuntu que traga um mutter novo substitui o modificado, e as janelas voltam
a aparecer nas transmissões. A extensão avisa no login quando isso acontece ("Hide from Capture
está inativa"). Para refazer:

```bash
./mutter/build.sh && ./install.sh
```

Se o patch deixar de aplicar numa versão nova do mutter, o `build.sh` falha no passo
`quilt push` e nada é instalado.

Ao mudar o patch, aumente o número em [mutter/REVISION](mutter/REVISION). Ele vira o sufixo
`+hfcN` da versão do pacote, e é por ele que o `apt` entende o build novo como atualização do
que já está instalado.

## Teste automático

[tests/run.sh](tests/run.sh) sobe um GNOME Shell sem tela num container com os pacotes de
`dist/`, liga a extensão, abre janelas de cores conhecidas e grava uma transmissão de monitor
pelo mesmo caminho que o compartilhamento de tela usa (`org.gnome.Mutter.ScreenCast` e
PipeWire). Confere, quadro a quadro, quais cores estão na transmissão.

Antes da bateria, [tests/wayland.py](tests/wayland.py) abre programas nativos de Wayland
(GTK 4), escondidos por regra, pelo `.desktop` e pelo serviço D-Bus (este com a extensão
desligada), e lê **todos** os quadros da transmissão: a janela não pode aparecer nem no
primeiro quadro depois de abrir.

O container não tem placa de vídeo, então esse teste passa pelo caminho de cópia em memória.

### Na máquina de verdade

[tests/host-run.sh](tests/host-run.sh) faz o mesmo sem container: sobe um segundo GNOME Shell,
sem tela, com o mutter que está instalado e a placa de vídeo real. Ele roda isolado da sessão
aberta (pasta pessoal, D-Bus e PipeWire próprios, sem tocar em som nem Bluetooth) e não muda
nenhuma configuração sua.

```bash
./tests/host-run.sh
```

Além da bateria do container, ele roda:

- [tests/dmabuf.py](tests/dmabuf.py): lê a transmissão como navegadores e OBS leem numa
  máquina com placa de vídeo, pedindo buffers DMA-BUF
  ([tests/dmabuf_grab.c](tests/dmabuf_grab.c)).
- [tests/app.py](tests/app.py), se `HFC_APP` apontar um programa: abre o programa e confere
  que as janelas dele estão na tela e fora da transmissão. Exemplo com o anno-copiloto:

```bash
HFC_APP="$PWD/tests/app-anno-copiloto.sh" ./tests/host-run.sh
```

O que nenhum dos dois testes cobre é a sessão com monitor de verdade: nela o mutter apresenta
os quadros pelo KMS, e não num monitor virtual. O redesenho da transmissão é o mesmo código.
