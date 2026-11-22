# TurBoy2

Bot de download (vídeo/áudio/site) em Python.
Roda somente no Linux (Ubuntu).

## Instalação (.deb — Ubuntu e derivados)

```bash
sudo apt install ./turboy2_77_all.deb     # resolve ffmpeg, wget, python3-venv sozinho
turboy2                                   # ou abra "TurBoy2" no menu de aplicativos
```

Remover: `sudo apt remove turboy2` (seus dados em `~/.config/turboy2` e `~/.local/share/turboy2` ficam). Gerar o pacote: `packaging/build_deb.sh <versão>` (dados do pacote em `packaging/project.conf`).

## Onde ficam os dados (padrão XDG — o código é somente leitura)

| Pasta | Conteúdo |
|---|---|
| `~/.config/turboy2` | `turboy2-config.json` |
| `~/.local/share/turboy2` | `venv/`, `bin/` (bgutil-pot, AtomicParsley), `tool_versions.json` |
| `~/.local/state/turboy2` | tempos, estado anti-bloqueio, selos de checagem, `crash.log` |
| `~/.cache/turboy2` | zips temporários |

Arquivos da pasta do código (v74 e anteriores) são movidos sozinhos, uma única vez. Instalado pelo `.deb` (arquivo `PACKAGED`), o programa não cria atalhos nem roda apt: o pacote cuida do comando e das dependências.

## Uso (sem o .deb)

```bash
python3 main.py
```

Na primeira execução o programa cria sozinho o comando **`turboy2`**: o atalho fica em
`~/.local/bin` e um link em `/usr/local/bin` (pede a senha do sudo **uma única vez**), então basta digitar
`turboy2` em qualquer pasta e em qualquer terminal, na hora. Ao abrir uma versão nova, o comando
é religado nela automaticamente. Se o sudo for negado, o programa avisa e tenta de novo só depois de 24h
(até lá, use `~/.local/bin/turboy2`). Para remover: `sudo rm /usr/local/bin/turboy2 ~/.local/bin/turboy2`.
O comando antigo `clidownconvert` (v57 e anteriores) é removido automaticamente, e `clidown-*.json` é migrado para `turboy2-*.json` sem perder dados.

Na primeira execução o TurBoy2 prepara tudo sozinho: instala via apt o que
faltar (`python3-venv`, `ffmpeg`, `wget` — pede a senha do sudo), cria o
ambiente virtual (`~/.local/share/turboy2/venv`) e instala o `requirements.txt` nele.

**No máximo 1x a cada 24h** (no início do programa) ele verifica e atualiza automaticamente — antes disso, abre direto; falta de ffmpeg/wget ou falha na checagem anterior (ex.: sem internet) força a checagem. Manual: *Gerenciamento > Dependências*:

| O quê | Como |
|---|---|
| yt-dlp (`yt-dlp[default]`, inclui o solver JS yt-dlp-ejs; requer Deno ≥ 2.3), mutagen, curl_cffi | `pip install --upgrade` (se mudar, o programa reinicia sozinho) |
| ffmpeg, wget, miniaturas (ffmpegthumbnailer, gst-*), AV1 (gstreamer libav/bad), mediainfo, aria2 | `apt` — `apt update` 1x por dia; sudo só se houver algo a instalar/atualizar |
| deno, bgutil-pot (PO Token), AtomicParsley | último release do GitHub, com conferência de sha256 e troca atômica |

Sem internet, avisa e abre com o que já está instalado.

## Arquitetura

```
main.py                  # entrypoint + menu principal
config.py                 # config (~/.config/turboy2/turboy2-config.json)
paths.py                  # pastas XDG (config/dados/estado/cache) e modo PACKAGED
packaging/                # .deb: build_deb.sh, project.conf, ícones, .desktop
ui.py                      # menus e prompts
i18n.py                    # idiomas: t("texto") devolve o texto no idioma ativo
lang_en.py                 # traduções para English (US) (chave = texto original em português)
colors.py                  # paleta única (7 cores)
textfmt.py                 # largura de texto/emojis em células e ícones
tools.py                   # instala/atualiza pacotes apt (ver SYSTEM_PACKAGES), deno, curl_cffi, bgutil-pot (PO Token)
network.py                 # detecção do gateway + reset wifi/IP
bootstrap.py               # venv + dependências (Linux), roda antes de tudo
engine/
  classify.py              # decide, por link, media (yt-dlp) x site (wget)
  naming.py                 # tipo de URL, format string, template de nomes
  ytdlp_runner.py           # yt-dlp como biblioteca Python
  progress.py              # etapas + histórico de tempos (estimativas)
  dashboard.py             # menu dinâmico: grupo, item, barras por etapa, resumo
  site_cloner.py            # mirror de sites via wget
```

## Trilhas de áudio (dublagens)

No modo Vídeo, `Configurações > Vídeo > [4] Trilhas De Áudio` lista os 30 idiomas da dublagem automática do YouTube. Cada idioma tem o seu código na tela: `1a` marca/desmarca a trilha de áudio e `1s` a legenda (vários de uma vez: `1a 3a 1s`); a ordem das marcas é a ordem das trilhas no MKV. A Original é sempre a 1ª (fixa) e é a única por padrão; `[T]` marca todos e `[L]` limpa. Idioma marcado que o vídeo não tem é pulado; áudio-descrição e variantes DRC nunca entram; sites sem idioma por faixa seguem com 1 áudio. A 1ª trilha é a padrão e cada uma leva o seu idioma. Salvo em `AudioLanguages` na config. Código: `engine/audiotracks.py` e `audio_languages.py`.

## Legendas

Na mesma tela (`Configurações > Vídeo > [4] Trilhas De Áudio`), `[S]` liga/desliga as legendas (OFF por padrão); ligadas, aparece a coluna de legendas e número + `s` marca o idioma (ex.: `1s 3s`), na ordem de marcação. Entram a legenda manual do criador e a automática no idioma do próprio vídeo; a tradução automática nunca (dispara erro 429). São convertidas para SRT e embutidas no MKV (sem .srt soltos), com o idioma de cada uma e nenhuma como padrão. Idioma sem legenda ou erro ao baixar: o vídeo segue sem ela e o programa avisa. Usa a mesma pausa (Sleep) do anti-bloqueio. Salvo em `Subtitles` e `SubtitleLanguages`.

## Idiomas

English (US) é o padrão; Português (Brasil) em Configurações > `[L]` Idioma/Language (salvo em `Language` no `turboy2-config.json`). O idioma ativo (mini bandeira colorida + nome + sigla) aparece no Menu Principal, acima do Modo (um embaixo do outro). Para traduzir um texto novo: envolva-o em `t("...")` no código e adicione a tradução em `lang_en.py`.

## Anti-bloqueio (pilar do projeto)

Tudo em `engine/antiblock.py`:

- **Mesmas defesas no download e na enumeração** (proxy, cookies, PO Token, impersonate, geo).
- **Pausas:** 5–10 s (config *Sleep*) antes de cada arquivo baixado; entre listagens, entre páginas de site e entre requisições do enumerador de site. *Sleep = 0* desliga tudo e é sinalizado em vermelho.
- **Retentativa inteligente:** erro permanente (privado, removido, só p/ membros) não é repetido; entre tentativas do mesmo item a pausa dobra (teto 120 s).
- **Detecção de bloqueio:** limite de sessão do YouTube, HTTP 429, "confirme que não é um robô". O lote **para** na hora, o resto fica `pendente` no log e o bloqueio é registrado (`.antiblock_state.json`, ~1 h): ao tentar retomar antes, o programa avisa e pergunta.
- **Teto opcional de downloads/hora** (Configurações > Anti-Bloqueio > 9; 0 = sem teto). Referência da wiki do yt-dlp: ~300/h sem conta, ~2000/h com conta.

## Notas importantes

- **yt-dlp é usado como biblioteca** (`import yt_dlp`), não como binário solto —
  permite plugar o PO Token
  provider diretamente.
- **YouTube em 2026 exige PO Token** pra maioria dos formatos em alta qualidade.
  O TurBoy2 baixa automaticamente o `bgutil-pot` — um binário Rust standalone
  (`jim60105/bgutil-ytdlp-pot-provider-rs`) que gera o token sob demanda, um
  vídeo de cada vez. **Não precisa de Docker nem Node.js rodando** — é só um
  binário chamado pontualmente pelo yt-dlp.
- **Reset Wifi/IP**: detecta o gateway padrão sem libs compiladas (parse nativo
  por SO) e abre a página do roteador no navegador, com instruções genéricas —
  a automação do clique de reboot não é possível (varia por fabricante).
- **Terminal limpo:** a saída do yt-dlp e dos auxiliares (Deno, PO Token, impersonate,
  AtomicParsley, mutagen, wget, ffmpeg/ffprobe) é silenciada; só o menu dinâmico aparece.
  Os vídeos individuais colados viram um único grupo "Individuais".
- **Capa como miniatura:** o TurBoy2 ajusta (só no usuário, sem sudo) o `ffmpegthumbnailer`
  em `~/.local/share/thumbnailers` com a opção `-m`, para o gerenciador de arquivos mostrar a
  capa embutida em vez de um quadro do vídeo. Idempotente; limpa o cache de miniaturas só quando muda.
- **Formato final:** no modo Video todo vídeo termina em **`.mkv`** (qualquer plataforma). Item marcado
  `ok` no log com outro formato (ex.: `.mp4` de build antiga) é baixado de novo como `.mkv`, e `.mp4` com o
  mesmo ID de um `.mkv` existente é apagado como resíduo. O menu **Converter** também gera `.mkv` (áudio: `.mp3`).
- **Modo Site (wget):** clona páginas como estão — vídeos/mídias referenciados não são convertidos, para
  não quebrar os links do HTML. A regra do `.mkv` vale só para downloads de mídia (yt-dlp).
- Cada link colado é classificado **individualmente** (media vs site) usando
  os extractors nativos do yt-dlp — nenhum domínio é hardcoded.

### Status do item: OK / INCOMPLETE / ERROR
Cada item termina em ✅ verde (OK), 🟠 laranja (INCOMPLETE) ou ❌ vermelho (ERROR); o resumo do grupo e o "Total geral" mostram os três. **INCOMPLETE** = na melhor resolução dentro do limite só existe fps acima do teto (ex.: teto 30 fps e o 1080p só existe em 60): **nada é baixado** (não desce de resolução nem converte), o item é avisado em laranja e gravado no log como `incompleto`. Para baixar depois: suba o `FPS Máximo` em `Configurações > Vídeo` e baixe o link de novo (ou use `Enter` sem link para retomar pelos logs) — só os itens que faltam são baixados, com a config atual.
