<div align="center">

# Plugin Poster

**Оформляет посты о плагинах для канала прямо из файла плагина**

![Python](https://img.shields.io/badge/Python%203.11+-3776AB?logo=python&logoColor=white)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

</div>

## О проекте

Бот-оформитель постов для канала с плагинами.

- **Новый плагин:** присылаешь файл, выбираешь категорию, бот публикует пост.
- **Обновление:** присылаешь файл с новой версией и пишешь, что нового.

Всё остальное бот берёт из метаданных файла сам (через AST, файл не исполняется): название, версию, описание, автора, минимальную версию клиента, наличие настроек и список команд. Под постом кнопки, каталог опубликованного хранится локально.

## Запуск

```sh
pip install aiogram python-dotenv
cp .env.example .env   # BOT_TOKEN, CHANNEL_ID, ADMIN_IDS
python main.py
```

---

<p align="center">Автор: <b>severom</b> · нужен похожий бот? Пишите в Telegram <a href="https://t.me/cunemu"><b>@cunemu</b></a></p>
