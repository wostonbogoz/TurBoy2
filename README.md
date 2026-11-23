<div align="center">

<img src="assets/turboy2-logo.png" width="160" alt="TurBoy2 logo">

# 🚀 TurBoy2

### The most complete download manager for Linux — videos, whole channels, playlists, MP3 and entire websites

![Version](https://img.shields.io/badge/version-77-00bcd4?style=for-the-badge)
![Python](https://img.shields.io/badge/python-3.10%2B-9c27b1?style=for-the-badge&logo=python&logoColor=white)
![Ubuntu](https://img.shields.io/badge/Ubuntu-only-ff9800?style=for-the-badge&logo=ubuntu&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-099981?style=for-the-badge)
![Built with Claude Code](https://img.shields.io/badge/built%20with-Claude%20Code-f23645?style=for-the-badge)

**🇺🇸 English** · [🇧🇷 Português](README.pt-BR.md)

![TurBoy2 Menu](assets/turboy2-menu.png)

</div>

---

## 🆕 What is this?

**TurBoy2 is the new version of TurBoy — rewritten in Python, made specifically for Linux (Ubuntu), and built with the help of [Claude Code](https://claude.com/claude-code).** 🤖

> 🔵 yt-dlp + ffmpeg + wget under the hood, wrapped in a simple menu that does the hard parts for you: **no blocks, no corrupted files, no babysitting.**

---

## 💡 Why I built it

I tried every download manager out there. None met my expectations: they were **incomplete, hard to use**, and the best ones on the market were **paid — and still didn't deliver**. So I built the one I wanted. 💪

---

## 🏆 The most complete download manager ever built

By far. Here is what sets TurBoy2 apart:

| | Feature | Why it matters |
|---|---|---|
| 🛡️ | **Anti-block system** | Built to download **entire channels and playlists** without being blocked or interrupted by the servers |
| 🧬 | **Anti-corruption system** | Full integrity check on every file + **ext4** + **.mkv** = the safest combo for your library |
| 🎞️ | **Best quality, always** | Picks the **highest bitrate** inside your resolution/FPS cap (up to 8K) |
| 🔁 | **Smart re-downloads** | Fixes broken files and fetches **new videos** from your channels/playlists |
| 🔊 | **Auto volume normalization** | MP3 conversion is normalized automatically (EBU R128) |
| 🌍 | **Multi-audio in ONE file** | Original track + dubbed tracks in many languages, all inside a single `.mkv` |
| 💬 | **Subtitles in the same file** | Pick the languages — embedded in the `.mkv`, no loose `.srt` |
| 🖼️ | **Official covers** | Downloaded from the platform and shown in your file manager |
| 🌐 | **Whole websites** | Mirror full sites with integrity checks |
| 🔄 | **Converter** | Video → `.mkv`, audio → `.mp3` |

![TurBoy2 Download Progress 0](assets/turboy2-download-progress-0.png)
![TurBoy2 Download Progress 1](assets/turboy2-download-progress-1.png)
![TurBoy2 Download Progress Complete](assets/turboy2-download-progress-complete.png)

---

## 🛡️ Anti-block (the pillar of the project)

Downloading hundreds of videos usually gets you blocked. TurBoy2 is designed so it doesn't:

- 🔵 **Browser impersonation** (Chrome/Edge/Safari), geo-bypass, proxy support, **PO Token** and JS solver (Deno) — fetched and updated automatically
- 🟣 **Randomized pauses** between files, pages and requests (default 5–10 s)
- 🟠 **Smart retries** — permanent errors (private/removed) aren't retried; waits double between attempts (cap 120 s)
- 🔴 **Block detection** (HTTP 429, session limit, "not a bot") → the batch **stops safely**, the rest stays `pending`, and you resume later with no loss
- 🟢 Optional **downloads-per-hour cap**

## 🧬 Anti-corruption

- ✅ Videos are **remuxed to `.mkv` without re-encoding** (no quality loss)
- ✅ After each download the **whole file is decoded** by ffmpeg to catch truncation and broken frames — plus duration check and **SHA-256** checksum for future verification
- ✅ Leftovers (`.part`, fragments) are cleaned automatically; corrupted items are **re-downloaded**
- ✅ **Why Ubuntu?** ext4 (journaling) + Matroska (very resilient container) + a Linux-native toolchain make the most reliable setup against corrupted files

## 🔁 Downloads, re-downloads and updates

Press `Enter` with no link and TurBoy2:

1. 🔍 Checks your logs against the files on disk
2. 🩹 Re-downloads **missing, failed or corrupted** items
3. 🆕 Looks for **new videos** in the channels, playlists and sites you already downloaded
4. ⬇️ Downloads only what's missing, with your current settings

Item status is always clear: ✅ **OK** · 🟠 **INCOMPLETE** (the quality you asked for doesn't exist — nothing is downgraded silently) · ❌ **ERROR**

## 🎧 Audio, dubs and subtitles

- 🟢 **MP3**: 320 kbps by default, volume **normalized automatically**
- 🟣 **30 dubbed languages** (YouTube auto-dub) in the same `.mkv`, each track tagged by language, original always first
- 🔵 **Subtitles** (manual + auto in the video's language) embedded as SRT inside the `.mkv`

```text
Example: type  1a 3a 1s   →  audio tracks 1 and 3 + subtitle 1
```

![TurBoy2 Language - Audio Track - Subtitle](assets/turboy2-language-audiotrack-subtitle.png)

## 🌍 Languages of the app

🇺🇸 English (default) · 🇧🇷 Português (Brasil) — switch in **Settings → Language**.

---

## ⚡ Install

### 📦 Option 1 — .deb package (recommended)

Download `turboy2_77_all.deb` from the [Releases](https://github.com/wostonbogoz/TurBoy2/releases) page, then:

```bash
sudo apt install ./turboy2_77_all.deb
```

Or download and install in one go:

```bash
wget https://github.com/wostonbogoz/TurBoy2/releases/download/v77/turboy2_77_all.deb
sudo apt install ./turboy2_77_all.deb
```

**First run:** TurBoy2 installs and updates everything it needs (ffmpeg, wget, yt-dlp, Deno, PO Token…). Updates are checked at most once every 24 h.

**Then, from anywhere in the terminal:**

```bash
turboy2
```

…or click the **TurBoy2** icon in the Ubuntu applications menu. 🖱️

![TurBoy2 Icon Ubuntu Applications Menu 0](assets/turboy2-icon-ubuntu-aplications-menu-0.png)
![TurBoy2 Icon Ubuntu Applications Menu 1](assets/turboy2-icon-ubuntu-aplications-menu-1.png)

> 💡 **Icon not in the apps grid?** Ubuntu hides apps that are pinned to the dock. Unpin TurBoy2 (right-click → *Remove from favorites*) and it shows up in the grid. You can always find it by pressing `Super` and typing `turboy2`.

**Update** (install the newer `.deb` over the old one — your settings are kept):

```bash
sudo apt install ./turboy2_NEW_VERSION_all.deb
```

Same version number but a rebuilt `.deb`? Force the reinstall:

```bash
sudo apt install --reinstall ./turboy2_77_all.deb
```

**Check what is installed:**

```bash
dpkg -s turboy2 | grep -E "Status|Version"
```

#### 🗑️ Uninstall (.deb)

```bash
sudo apt remove turboy2
```

**Uninstall + purge** (also removes the package's config files):

```bash
sudo apt purge turboy2
```

**Remove your personal data too** (settings, logs, downloaded tools — your downloaded videos are NOT touched):

```bash
rm -rf ~/.config/turboy2 ~/.local/share/turboy2 ~/.local/state/turboy2 ~/.cache/turboy2
```

### 🧪 Option 2 — From source (Ubuntu 22.04+)

```bash
git clone https://github.com/wostonbogoz/TurBoy2.git
cd TurBoy2
python3 main.py
```

**First run:** TurBoy2 installs what's missing (python3-venv, ffmpeg, wget), creates its own virtual environment, installs and updates the tools it needs, and creates the global command (asks for `sudo` once). Then, from anywhere in the terminal:

```bash
turboy2
```

> 🖱️ On first run it also adds the **TurBoy2 icon to the Ubuntu applications menu** (for your user only, no `sudo`). Press `Super` and type `turboy2` if you don't see it in the grid.

#### 🗑️ Uninstall (source)

Remove the global command, the launcher, the applications-menu icon and your personal data (your downloaded videos are NOT touched):

```bash
sudo rm -f /usr/local/bin/turboy2
rm -f ~/.local/bin/turboy2
rm -f ~/.local/share/applications/turboy2.desktop
rm -f ~/.local/share/icons/hicolor/*/apps/turboy2.*
rm -rf ~/.config/turboy2 ~/.local/share/turboy2 ~/.local/state/turboy2 ~/.cache/turboy2
```

Then delete the folder you cloned (adjust the path if you cloned somewhere else):

```bash
rm -rf ~/TurBoy2
```

---

## 🎮 Dead-simple menu

```text
[1] 🔗 Download URL
[2] 📋 Download URL List (.txt)
[3] 🔀 Download │ Convert
[4] 🛠️ Settings
[5] 📦 Management & Installs
[X] 🚪 Exit
```

Paste a link (video, channel, playlist or site) and press `Enter`. That's it.

---

## ⚠️ Honest notes

- 🎯 I focused **much more on video downloads**, a little on **MP3 + volume normalization**. **Converter** and **site download** were *not* heavily tested — if you hit a problem, please [open an issue](https://github.com/wostonbogoz/TurBoy2/issues). 🙏
- 🇧🇷 The Brazilian Portuguese option exists because **I'm Brazilian**. Want your language? Add it, or change TurBoy2 however you like — it's **open source** and you can use **Claude Code** to do it, just like I did. 🤝
- ⏳ Even with Claude Code, TurBoy2 took about **6 months** of bug fixes, improvements and new ideas to reach excellence — this is **version 77**.
- ⚖️ Use TurBoy2 for content you have the right to download and respect each platform's terms and copyright laws. You are responsible for what you download.

## 🙏 Credits

Built by a Brazilian developer with the help of **[Claude Code](https://claude.com/claude-code)** (Anthropic) — and powered by the amazing open-source work of **[yt-dlp](https://github.com/yt-dlp/yt-dlp)**, **[FFmpeg](https://ffmpeg.org/)** and **[GNU Wget](https://www.gnu.org/software/wget/)**.

## 📄 License

[MIT](LICENSE) — free to use, modify and share. ⭐ **If TurBoy2 helped you, leave a star!**

---

## 🙏 Final thoughts

If it weren't for **God** and His love, and for **God** having placed my mother, **LusMaria Ferreira**, in my life, I would never have made it this far. 🕊️

First of all, **thank you, God**. Then, **thank you, Mom** — for everything you are and everything you did for me. ❤️

> *"Jesus said to him, 'I am the way, and the truth, and the life. No one comes to the Father except through me.'"*
> — **John 14:6**
