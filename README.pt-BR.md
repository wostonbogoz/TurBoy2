<div align="center">

<img src="assets/turboy2-logo.png" width="160" alt="Logo do TurBoy2">

# 🚀 TurBoy2

### O gerenciador de downloads mais completo para Linux — vídeos, canais e playlists inteiros, MP3 e sites completos

![Versão](https://img.shields.io/badge/vers%C3%A3o-77-00bcd4?style=for-the-badge)
![Python](https://img.shields.io/badge/python-3.10%2B-9c27b1?style=for-the-badge&logo=python&logoColor=white)
![Ubuntu](https://img.shields.io/badge/Ubuntu-only-ff9800?style=for-the-badge&logo=ubuntu&logoColor=white)
![Licença](https://img.shields.io/badge/licen%C3%A7a-MIT-099981?style=for-the-badge)
![Feito com Claude Code](https://img.shields.io/badge/feito%20com-Claude%20Code-f23645?style=for-the-badge)

[🇺🇸 English](README.md) · **🇧🇷 Português**

![TurBoy2 Menu](assets/turboy2-menu.png)

</div>

---

## 🆕 O que é isto?

**O TurBoy2 é a nova versão do TurBoy — reescrito em Python, feito especificamente para Linux (Ubuntu) e criado com a ajuda do [Claude Code](https://claude.com/claude-code).** 🤖

> 🔵 yt-dlp + ffmpeg + wget por baixo, dentro de um menu simples que faz o trabalho difícil por você: **sem bloqueios, sem arquivos corrompidos, sem precisar ficar vigiando.**

---

## 💡 Por que eu criei

Testei todos os gerenciadores de download que existem. Nenhum atendia as minhas expectativas: vinham **incompletos, difíceis de usar**, e os melhores do mercado eram **pagos — e mesmo assim não entregavam**. Então fiz o que eu queria. 💪

---

## 🏆 Sem dúvida, e de longe, o gerenciador de downloads mais completo já construído

Veja o que diferencia o TurBoy2:

| | Recurso | Por que importa |
|---|---|---|
| 🛡️ | **Sistema anti-bloqueio** | Feito para baixar **canais e playlists inteiros** sem ser barrado ou interrompido pelos servidores |
| 🧬 | **Sistema anti-corrupção** | Checagem completa de integridade em cada arquivo + **ext4** + **.mkv** = a combinação mais segura para a sua biblioteca |
| 🎞️ | **Sempre a melhor qualidade** | Escolhe a **maior taxa de bits** dentro do seu limite de resolução/FPS (até 8K) |
| 🔁 | **Re-downloads inteligentes** | Corrige arquivos quebrados e busca **vídeos novos** dos seus canais/playlists |
| 🔊 | **Normalização de volume automática** | A conversão para MP3 já sai normalizada (EBU R128) |
| 🌍 | **Várias trilhas de áudio em UM arquivo** | Trilha original + dublagens em vários idiomas, tudo dentro de um único `.mkv` |
| 💬 | **Legendas no mesmo arquivo** | Escolha os idiomas — embutidas no `.mkv`, sem `.srt` solto |
| 🖼️ | **Capas oficiais** | Baixadas da plataforma e mostradas no gerenciador de arquivos |
| 🌐 | **Sites inteiros** | Baixa sites completos com checagem de integridade |
| 🔄 | **Conversor** | Vídeo → `.mkv`, áudio → `.mp3` |

![TurBoy2 Download Progress 0](assets/turboy2-download-progress-0.png)
![TurBoy2 Download Progress 1](assets/turboy2-download-progress-1.png)
![TurBoy2 Download Progress Complete](assets/turboy2-download-progress-complete.png)

---

## 🛡️ Anti-bloqueio (o pilar do projeto)

Baixar centenas de vídeos costuma te bloquear. O TurBoy2 foi desenhado para que isso não aconteça:

- 🔵 **Impersonate de navegador** (Chrome/Edge/Safari), geo-bypass, suporte a proxy, **PO Token** e solver de JS (Deno) — baixados e atualizados automaticamente
- 🟣 **Pausas aleatórias** entre arquivos, páginas e requisições (padrão 5–10 s)
- 🟠 **Retentativas inteligentes** — erros permanentes (privado/removido) não são repetidos; a espera dobra entre tentativas (teto de 120 s)
- 🔴 **Detecção de bloqueio** (HTTP 429, limite de sessão, "não é um robô") → o lote **para com segurança**, o resto fica `pendente` e você retoma depois sem perder nada
- 🟢 **Teto de downloads por hora** opcional

## 🧬 Anti-corrupção

- ✅ Vídeos são **remuxados para `.mkv` sem recodificar** (sem perda de qualidade)
- ✅ Após cada download o **arquivo inteiro é decodificado** pelo ffmpeg para pegar truncamento e quadros quebrados — mais checagem de duração e **checksum SHA-256** para verificações futuras
- ✅ Resquícios (`.part`, fragmentos) são limpos automaticamente; itens corrompidos são **baixados de novo**
- ✅ **Por que Ubuntu?** ext4 (com journaling) + Matroska (contêiner muito resiliente) + ferramentas nativas do Linux formam a configuração mais confiável contra arquivos corrompidos

## 🔁 Downloads, re-downloads e atualizações

Aperte `Enter` sem digitar link e o TurBoy2:

1. 🔍 Confere os logs com os arquivos no disco
2. 🩹 Baixa de novo os itens **ausentes, com erro ou corrompidos**
3. 🆕 Procura **vídeos novos** nos canais, playlists e sites que você já baixou
4. ⬇️ Baixa só o que falta, com a sua configuração atual

O status de cada item é sempre claro: ✅ **OK** · 🟠 **INCOMPLETO** (a qualidade pedida não existe — nada é rebaixado em silêncio) · ❌ **ERRO**

## 🎧 Áudio, dublagens e legendas

- 🟢 **MP3**: 320 kbps por padrão, volume **normalizado automaticamente**
- 🟣 **30 idiomas de dublagem** (dublagem automática do YouTube) no mesmo `.mkv`, cada trilha com o seu idioma, a original sempre primeira
- 🔵 **Legendas** (manual + automática no idioma do vídeo) embutidas como SRT dentro do `.mkv`

```text
Exemplo: digite  1a 3a 1s   →  trilhas de áudio 1 e 3 + legenda 1
```

![TurBoy2 Language - Audio Track - Subtitle](assets/turboy2-language-audiotrack-subtitle.png)

## 🌍 Idiomas do aplicativo

🇺🇸 English (padrão) · 🇧🇷 Português (Brasil) — troque em **Configurações → Idioma**.

---

## ⚡ Instalação

### 📦 Opção 1 — Pacote .deb (recomendado)

Baixe o `turboy2_77_all.deb` na página de [Releases](https://github.com/wostonbogoz/TurBoy2/releases) e rode:

```bash
sudo apt install ./turboy2_77_all.deb
```

Ou baixe e instale de uma vez:

```bash
wget https://github.com/wostonbogoz/TurBoy2/releases/download/v77/turboy2_77_all.deb
sudo apt install ./turboy2_77_all.deb
```

**Primeira execução:** o TurBoy2 instala e atualiza tudo o que precisa (ffmpeg, wget, yt-dlp, Deno, PO Token…). As atualizações são checadas no máximo 1 vez a cada 24 h.

**Depois, de qualquer lugar no terminal:**

```bash
turboy2
```

…ou clique no ícone **TurBoy2** no menu de aplicativos do Ubuntu. 🖱️

![TurBoy2 Icon Ubuntu Applications Menu 0](assets/turboy2-icon-ubuntu-aplications-menu-0.png)
![TurBoy2 Icon Ubuntu Applications Menu 1](assets/turboy2-icon-ubuntu-aplications-menu-1.png)

> 💡 **Ícone não aparece na grade de aplicativos?** O Ubuntu esconde da grade os apps fixados na barra lateral. Desafixe o TurBoy2 (botão direito → *Remover dos favoritos*) e ele aparece na grade. Você também o encontra apertando `Super` e digitando `turboy2`.

**Atualizar** (instale o `.deb` novo por cima do antigo — suas configurações são mantidas):

```bash
sudo apt install ./turboy2_NOVA_VERSAO_all.deb
```

Mesmo número de versão, mas o `.deb` foi refeito? Force a reinstalação:

```bash
sudo apt install --reinstall ./turboy2_77_all.deb
```

**Ver o que está instalado:**

```bash
dpkg -s turboy2 | grep -E "Status|Version"
```

#### 🗑️ Desinstalar (.deb)

```bash
sudo apt remove turboy2
```

**Desinstalar + purge** (remove também os arquivos de configuração do pacote):

```bash
sudo apt purge turboy2
```

**Apagar também seus dados pessoais** (configurações, logs, ferramentas baixadas — seus vídeos baixados NÃO são apagados):

```bash
rm -rf ~/.config/turboy2 ~/.local/share/turboy2 ~/.local/state/turboy2 ~/.cache/turboy2
```

### 🧪 Opção 2 — A partir do código-fonte (Ubuntu 22.04+)

```bash
git clone https://github.com/wostonbogoz/TurBoy2.git
cd TurBoy2
python3 main.py
```

**Primeira execução:** o TurBoy2 instala o que faltar (python3-venv, ffmpeg, wget), cria o próprio ambiente virtual, instala e atualiza as ferramentas de que precisa e cria o comando global (pede `sudo` uma vez). Depois, de qualquer lugar no terminal:

```bash
turboy2
```

> 🖱️ Na primeira execução ele também adiciona o **ícone do TurBoy2 ao menu de aplicativos do Ubuntu** (só para o seu usuário, sem `sudo`). Aperte `Super` e digite `turboy2` se não o vir na grade.

#### 🗑️ Desinstalar (código-fonte)

Remova o comando global, o atalho, o ícone do menu de aplicativos e seus dados pessoais (seus vídeos baixados NÃO são apagados):

```bash
sudo rm -f /usr/local/bin/turboy2
rm -f ~/.local/bin/turboy2
rm -f ~/.local/share/applications/turboy2.desktop
rm -f ~/.local/share/icons/hicolor/*/apps/turboy2.*
rm -rf ~/.config/turboy2 ~/.local/share/turboy2 ~/.local/state/turboy2 ~/.cache/turboy2
```

Depois apague a pasta que você clonou (ajuste o caminho se clonou em outro lugar):

```bash
rm -rf ~/TurBoy2
```

---

## 🎮 Menu simples

```text
[1] 🔗 Baixar URL
[2] 📋 Baixar Lista De URLs (.txt)
[3] 🔀 Download │ Converter
[4] 🛠️ Configurações
[5] 📦 Gerenciamento E Instalações
[X] 🚪 Sair
```

Cole um link (vídeo, canal, playlist ou site) e aperte `Enter`. Só isso.

---

## ⚠️ Avisos honestos

- 🎯 Foquei **muito mais nos downloads de vídeo**, um pouco em **MP3 + normalização de volume**. **Conversor** e **download de sites** eu *não* cheguei a testar a fundo — se tiver problemas, por favor [abra uma issue](https://github.com/wostonbogoz/TurBoy2/issues). 🙏
- 🇧🇷 A opção em português existe porque **eu sou brasileiro**. Quer o seu idioma? Adicione, ou modifique o TurBoy2 como quiser — é **código aberto** e você pode usar o **Claude Code** para isso, como eu fiz. 🤝
- ⏳ Mesmo com o Claude Code, o TurBoy2 levou cerca de **6 meses** de correções de bugs, melhorias e novas ideias para chegar à excelência — esta é a **versão 77**.
- ⚖️ Use o TurBoy2 para conteúdo que você tem direito de baixar e respeite os termos de cada plataforma e as leis de direitos autorais. A responsabilidade pelo que baixar é sua.

## 🙏 Créditos

Criado por um desenvolvedor brasileiro com a ajuda do **[Claude Code](https://claude.com/claude-code)** (Anthropic) — e movido pelo incrível trabalho open source do **[yt-dlp](https://github.com/yt-dlp/yt-dlp)**, do **[FFmpeg](https://ffmpeg.org/)** e do **[GNU Wget](https://www.gnu.org/software/wget/)**.

## 📄 Licença

[MIT](LICENSE) — livre para usar, modificar e compartilhar. ⭐ **Se o TurBoy2 te ajudou, deixe uma estrela!**

---

## 🙏 Considerações finais

Se não fosse, primeiramente, por **Deus** e pelo Seu amor, e também por Ele ter colocado a minha mãe, **LusMaria Ferreira**, na minha vida, jamais eu teria chegado até aqui. 🕊️

Primeiramente, **obrigado, Deus**. Depois, **obrigado, mãe** — por tudo o que você é e por tudo o que fez por mim. ❤️

> *"Disse-lhe Jesus: Eu sou o caminho, e a verdade, e a vida; ninguém vem ao Pai, senão por mim."*
> — **João 14:6**
