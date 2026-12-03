# Poubelle — релизы

Отсюда скачивают и обновляют [Poubelle](https://matyunin.github.io/poubelle-releases/) — приложение для строки меню macOS,
которое следит за свободным местом и swap и помогает освободить диск.

**Скачать:** https://matyunin.github.io/poubelle-releases/

## Устройство

```
index.html, assets/      — сайт (GitHub Pages, ветка main, корень)
macos/appcast.xml        — лента обновлений Sparkle для macOS; её же читает сайт
<платформа>/…            — так же для будущих платформ
```

Архивы лежат не в git, а во вкладке **Releases**, с тегом `<платформа>-<версия>`: `macos-1.3.0` → `Poubelle-1.3.0.zip`.

Всё здесь, кроме сайта, обновляет `release.sh` из основного репозитория — руками ленту не правят.
