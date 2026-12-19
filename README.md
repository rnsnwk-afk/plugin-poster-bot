<p align="center">
  <picture>
    <source media="(max-width: 576px)" srcset="docs/readme/compact.svg">
    <img src="docs/readme/cover.svg" width="100%" alt="Plugin Poster — Из плагина в публикацию">
  </picture>
</p>

<p align="center">
  <a href="#start"><img src="docs/readme/start-blue.svg" alt="Запуск" width="112"></a> &nbsp;
  <a href="https://github.com/rnsnwk-afk/plugin-poster-bot/archive/refs/heads/main.zip"><img src="docs/readme/zip.svg" alt="Скачать ZIP" width="147"></a>
</p>

<p align="center"><strong>Оформляет посты о плагинах для канала прямо из файла плагина</strong></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-View_and_Reference-lightgrey" alt="View and Reference License"></a>
</p>

## <a><img src="docs/readme/plug.svg" width="35" alt="" align="absmiddle"></a>О проекте

Бот-оформитель постов для канала с плагинами.

- **Новый плагин:** присылаешь файл, выбираешь категорию, бот публикует пост.
- **Обновление:** присылаешь файл с новой версией и пишешь, что нового.

Всё остальное бот берёт из метаданных файла сам (через AST, файл не исполняется): название, версию, описание, автора, минимальную версию клиента, наличие настроек и список команд. Под постом кнопки, каталог опубликованного хранится локально.

<a id="start"></a>

## <a><img src="docs/readme/terminal.svg" width="35" alt="" align="absmiddle"></a>Запуск

```sh
pip install aiogram python-dotenv
cp .env.example .env   # BOT_TOKEN, CHANNEL_ID, ADMIN_IDS
python main.py
```

---

<p align="center">
  <a href="https://t.me/cunemu"><img src="docs/readme/dm-blue.svg" alt="Написать в Telegram" width="222"></a>
</p>

[Портфолио severom](https://github.com/rnsnwk-afk) · [Лицензия](LICENSE)
