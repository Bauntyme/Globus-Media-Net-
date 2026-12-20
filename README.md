# Globus Media

Bot va Mini App bir xil Neon katalogidan foydalanadi. Video Telegram’da saqlanadi. Neon’da kod, nom, poster manzili, tavsif, qism, sifat va Telegram fayl ID’si turadi. UZMOVi’dan olingan yozuvda video biriktirilmagan bo‘lsa, bot tomoshabinga tegishli sahifa havolasini jo‘natadi. Ayrim sahifalar obuna talab qilishi mumkin.

## Windows’da ishga tushirish

1. Python 3.12 bilan `KinoBot.cmd` faylini oching. Birinchi ishga tushirish uchun `.env.example` nusxasini `.env` nomi bilan saqlab, `BOT_TOKEN`, `ADMIN_ID` va Neon bergan `DATABASE_URL` qiymatlarini to‘ldiring. Bu kompyuterda ular allaqachon kiritilgan.
2. Vaqtinchalik HTTPS uchun `WEBAPP_URL` bo‘sh qoladi. Skript Cloudflare tunnelini ishga tushiradi. Yangi manzil Telegram menyusiga avtomatik yoziladi. Agar manzil endi yaratilgan bo‘lsa, DNS yangilanishi biroz vaqt olishi mumkin.
3. Telegram’da [Globus Media](https://t.me/Globus_Mediabot) botini ochib, `/start` yuboring. Eski xabardagi tugma oldingi manzilga ishora qilishi mumkin. Yangilangan «Kinolar» menyusini ishlating.
4. Kompyuter yoqilgan va internetga ulangan bo‘lsin. Bir vaqtda botning bitta nusxasi ishlasin.

## Kino qo‘shish

Katalogdagi 6012-kodli serialni qisqa `3` kodi bilan ham ochish mumkin. Bot birinchi qismni yuboradi. Qolgan qismlar pastdagi tugmalarda ko‘rinadi. Botda tayyor fayl bo‘lmasa, o‘sha qismning UZMOVi sahifasi yuboriladi. Sifat tanlansa, keyingi qismda ham shu sifat bor bo‘lsa saqlanadi.

Admin `/admin` orqali yo‘riqnomani ochadi. Faqat tarqatishga ruxsat berilgan videolarni yuboring. Har bir sifat va qism uchun tegishli faylni alohida yuboring. Video avtomatik ravishda boshqa sifatga aylantirilmaydi.

| Videoning izohi | Natija |
| --- | --- |
| `10001 Qish ertagi \| 1080p` | Yangi film yoki birinchi qism |
| `10001 Qish ertagi \| 720p` | Shu filmning ikkinchi sifati |
| `10001 Qish ertagi \| 720p \| 3` | 3-qism, 720p |
| `6012 - \| 1080p \| 3` | Katalogdagi 6012-kodga 3-qism qo‘shish |

Yangi filmga poster qo‘shish uchun izohning ikkinchi satriga ochiq HTTPS rasm manzilini, keyingi satrga tavsifni yozing. Yangi kod uchun 10000 dan katta bo‘sh raqam tanlash qulay. `/delete 10001` shu kodning barcha videolarini katalogdan o‘chiradi. UZMOVi’dan olingan film bo‘lsa, tashqi havola saqlanadi. Katalog yangilanishi 25 soniyagacha davom etishi mumkin.

## Ommaviy import

- `python genres.py` UZMOVi’dagi Hind kinolari, qo‘rqinchli filmlar va komediya sahifalaridan katalog filtrlarini to‘ldiradi. Dastur ishga tushganda va keyin har soatda UZMOVi’ning kunlik TOP 10 reytingini yangilaydi.

- `python sync_catalog.py --all` ochiq sayt xaritasidan filmlar va serial qismlarining sahifa manzillarini, ro‘yxatlardan posterlarni oladi. Mavjud video ID’lari saqlanadi. Batafsil ma’lumot birinchi ochishda olinadi.
- `python import_videos.py videos.csv` ustunlar va kodlarni tekshiradi. `python import_videos.py videos.csv --apply` mavjud kino kodlariga videolarni biriktiradi. Takroriy yozuvlar ustiga yozilmaydi. Telegram fayl ID’lari faqat shu bot uchun ishlaydi. CSV tekshiruvi videoning o‘zini Telegram’dan yuklab ko‘rmaydi.

```csv
code,part,quality,kind,file_id
6012,3,720p,video,TELEGRAM_FILE_ID
6012,3,1080p,video,OTHER_TELEGRAM_FILE_ID
```

## Keyinchalik Render’ga ko‘chirish

Repoda `render.yaml` tayyor. Mahalliy nusxani to‘xtatib, Render Blueprint orqali ulash va uchta maxfiy parametrni Render sozlamalarida kiritish mumkin. Render manzili va webhook siri avtomatik olinadi. Telegram yangilanishlari `/telegram` yo‘liga keladi. `/health` serverni tekshiradi. Mahalliy rejimga qaytishda avval Render nusxasini to‘xtating va bot webhook’ini o‘chiring.

`.env`, video fayllar, loglar va CSV fayllar Git’dan chiqarilgan. Chat yoki skrinshotda ko‘ringan kalitlarni yangilaganda yangi qiymatlarni `.env`ga qo‘yib botni qayta ishga tushiring.

## Sinovlar

`python -X utf8 -m unittest -v` Telegram’ga xabar jo‘natmasdan bot, sifat, qism, admin, API imzosi hamda webhook’ni tekshiradi.

[Telegram Mini Apps](https://core.telegram.org/bots/webapps) · [Telegram Bot API](https://core.telegram.org/bots/api) · [UZMOVi](https://uzmovi.net/) · [Render Blueprint](https://render.com/docs/blueprint-spec)

# Globus-Media-Net-
