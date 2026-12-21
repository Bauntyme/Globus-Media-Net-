# Globus Media

Bot va Mini App bir xil Neon katalogidan foydalanadi. Video Telegram’da saqlanadi. Neon’da kod, nom, poster manzili, tavsif, qism, sifat va Telegram video ID’si turadi. Bot videoni `sendVideo` orqali chatga yuboradi. Foydalanuvchiga kamida bitta videosi bor kinolar ko‘rsatiladi. Katalog importi faqat film ma’lumotlarini oladi.

## Render’da avtomatik import

Mavjud Render Web Service importni o‘zi ishga tushiradi. Alohida pullik xizmat yoki kanal kerak emas. Import admin hisobidan `@Zakirovs_ai` chatiga katalogdagi kino kodini yuboradi. U mos posterdagi sifat va qism tugmalarini tanlaydi. Kelgan Telegram videosini botga izohi bilan uzatadi va Neon’da kerakli yozuv paydo bo‘lganini tekshiradi. Noutbukda MP4 fayl saqlanmaydi. Manba botining roziligi va tarqatishga ruxsat bo‘lgan katalogdan foydalaning.

[Render Free](https://render.com/docs/free) 15 daqiqa kiruvchi trafik bo‘lmasa uyquga ketadi. Uyg‘onganida faol navbat Neon’dan davom etadi. Uzluksiz ishlash kafolatlanmaydi. Bepul tarifning oylik ishlash va trafik chegaralari bor.

1. Avval Render’da GitHub reposidan `render.yaml` orqali **globus-media** veb xizmatini ishga tushiring. `BOT_TOKEN`, `ADMIN_ID` va `DATABASE_URL` ni Render Environment bo‘limiga kiriting. Mavjud katalogni ishlatish uchun o‘sha Neon bazasini ulang. Kompyuterda shu botning boshqa nusxasi ishlamasin. Render’dagi `/health` javobi va Telegram’da `/admin` menyusini tekshiring.
2. `ADMIN_ID` birinchi versiyadagi owner hisobidir. `OWNER_ID` berilsa u ustun turadi. Mahalliy `.env` fayliga boshqa hisobning `IMPORT_ADMIN_ID` qiymatini, [Telegram API ilovasi](https://my.telegram.org/apps) bergan `TG_API_ID`, `TG_API_HASH` va o‘zingiz boshqaradigan Render Web Service HTTPS manzilini `PAIR_SERVICE_URL` sifatida yozing. Mahalliy va Render xizmatida bir xil owner hamda Neon bazasi bo‘lsin. Birinchi sozlashda admin ID Neon’da ro‘yxatdan o‘tadi. Render yangi adminni ishga tushganda o‘qiydi.
3. Windows’da `ImportSetup.cmd` ni oching. Admin telefonida Telegram → Sozlamalar → Qurilmalar → Kompyuterni ulash orqali QR kodni skanerlang. Telegram parol so‘rasa, faqat mahalliy oynaga kiriting. Dastur hisob ID’sini tekshiradi. Mos kelmasa yangi sessiyani tugatadi. To‘g‘ri hisob ulanganda Render xizmatiga Telegram akkauntidan foydalanish huquqi beriladi.
4. Telegram sessiyasi va API qiymatlari Render’ning ochiq kaliti bilan shifrlangan holda Neon’da saqlanadi. Dastur lokal sessiya fayli yaratmaydi. Render’da maxfiy `IMPORT_KEY` yoki kamida 24 belgili tasodifiy `WEBHOOK_SECRET` bo‘lishi kerak. Kalit yangilansa, qayta ulash talab qilinadi. Telegram → Qurilmalar menyusidan “Globus Media Import” sessiyasini istalgan payt tugatish mumkin. Qo‘lda sozlangan serverda `TG_SESSION`, `TG_API_HASH` va `TG_API_ID` uchalasi bo‘lsa, ular ustun turadi. Build Command — `pip install -r requirements.txt`, Start Command — `python -u server.py`.
5. `IMPORT_CODES=all` Neon’dagi UZMOVi kodlarini kichikdan kattaga navbatga qo‘yadi. Bir nechta kod bilan sinash uchun `IMPORT_CODES=9219,9165` kabi ro‘yxat bering. Navbat tayyor bo‘lgach botda owner sifatida `/import` ni ochib **Boshlash** tugmasini bosing. Shundan keyin noutbukni o‘chirish mumkin.
6. `/import` navbatni ko‘rsatadi. `/import stop` yangi so‘rovlarni to‘xtatadi. `/import start` davom ettiradi. `/import retry` tekshirilmagan kodlarni qaytaradi.

Cheklov boshlanganda bot faqat ownerga «Avto yuklash cheklovda» xabarini yuboradi. Import yoqilganida ikkala hisob har daqiqada @Zakirovs_ai chatidagi so‘nggi xabarlarni tekshiradi. Kutish paytida kod yuborilmaydi va tugmalar bosilmaydi. Bot tugmasidagi bir martalik ogohlantirish bosish paytida o‘qiladi. Boshqa Mini App ichida chiqadigan taymer chatga kelmasa, unga kirish yo‘q. Vaqt ko‘rsatilmasa, owner xabarida muddat taxminiy deb belgilanadi. «Import holati» tugmasi orqali aniq qolgan vaqtni ko‘rish mumkin. Muddat tugasa yoki Telegram uni ko‘rsatmasa, xabarda tegishli holat chiqadi.

Manba javob bermasa, noma’lum tugma, to‘liq ochilmagan qismlar yoki himoyalangan fayl uchrasa, tegishli kod tekshiruvga qolishi mumkin. Javob umuman kelmasa, ikkala hisob 55 daqiqa kutadi. Fayl tayyorlanayotgan bo‘lsa, kod keyinroq qayta tekshiriladi. Serial tugmalaridan aniqlangan qismlar chegarasi Neon’da saqlanadi. Qo‘lda qayta yuborilgan qism uchun keyingi bo‘sh raqam ko‘rsatiladi. 398-kod birinchi hisobga biriktirilgan. Ikkinchi hisob boshqa kodlarni oladi. Tugallanmagan kod uni boshlagan hisobda qoladi. Cheklov yoki qayta ishga tushishdan keyin ham o‘sha hisob davom etadi. Ikkala hisob uchun kod yuborish oralig‘i 10 soniya, qism, sahifa va sifat tugmalarini bosish oralig‘i kamida 2 soniya. Manba cheklov bildirsa, import aytilgan muddatga qo‘shimcha 10 soniya kutadi. Muddat berilmagan cheklov uchun 55 daqiqa va 10 soniya ajratiladi. Kutish muddati tugaganda ikkala hisob uchun kod yuborish oralig‘i yana 10 soniya bo‘ladi. Telegram belgilagan kutish muddati alohida hisobga olinadi. Kutish va tasdiqlangan qismlar Neon’da saqlanadi. Qayta ishga tushirish kutishni bekor qilmaydi. Butun katalogning tugash vaqti manba javoblari va qismlar soniga bog‘liq.

## Menyular

- Owner `/owner` orqali kinolar, statistika, admin ulanishi, import va tarqatishni boshqaradi.
- Admin `/admin` orqali video yuboradi, biriktiradi va o‘chiradi. Bot avtoimport uchun faqat shu hisob sessiyasini qabul qiladi.
- Owner “Xabar tarqatish”ni bosib matn yuboradi yoki `/broadcast matn` yozadi. Namuna tasdiqlangandagina xabar navbatga tushadi. `/cancel` keyingi yuborishlarni to‘xtatadi. Holatni owner menyusidan kuzatish mumkin.
- Obunachilar ro‘yxati yangi versiyadan boshlab `/start` bilan shakllanadi. `/stop` xabarlardan chiqaradi. Xizmat qayta ishga tushsa, navbatdagi xabarlar davom etadi. Javobi noma’lum yuborishlar takrorlanmaydi.

## Videoni tanish

Owner yoki admin videoni Telegram’da video sifatida yuboradi yoki izohini saqlab forward qiladi. Bot kod, nom, qism va sifatni izohdan aniqlaydi. Fayl nomidagi `Kod_9247`, `S01E12` yoki `720p` kabi belgilarni ham tekshiradi. Katalogdagi tavsif saqlanadi. Yangi ma’lumot uchun izohda `Nomi`, `Janr`, `Yili` va `Tavsif` kabi qatorlardan foydalanish mumkin.

Kod topilmasa, bot nomiga mos kodni taklif qiladi va savolga javob kutadi. Shu savolga `9247` yoki yangi film uchun `10001 Qish ertagi` deb javob bering. Oddiy kod qidiruvi avvalgidek ishlaydi. Har bir video uchun savol alohida saqlanadi. Javob berish uchun 24 soat bor. Bekor qilish uchun savolga `bekor` deb yozing. Qism kerak bo‘lsa yoki sifatlar noaniq bo‘lsa bot aniqlashtiradi. Qo‘lda tanlash uchun video xabariga javob sifatida `/bind 9247 12 406p` yuboring.

Sifat izoh, fayl nomi, keyin o‘lcham orqali aniqlanadi. Keng formatdagi 1280×556 video 720p sinfiga kiradi. 720×406 uchun balandlik 406p bo‘ladi. Aniqlanmagan variant «Asl sifat» deb saqlanadi. Bir kod, qism va sifat uchun mavjud video almashtirilmaydi.

Owner `/import gaps` orqali videosi yoki katalogda ko‘rsatilgan qismi yetishmayotgan kodlarni ko‘radi. Import boshlanganida va navbat oxirida Neon’dagi video ID’lari tekshiriladi. Video topilmagan kodlar navbatga qaytadi. Birinchi muvaffaqiyatsiz urinishdan keyin bir soat, ikkinchisidan keyin olti soat, keyingilarida bir kun kutiladi. Telegram uzatishni taqiqlasa, import to‘xtaydi va owner tekshiruvi kerak. Manbada yo‘q videoni admin qo‘lda biriktirishi mumkin.

Avto import videosi bor film yoki barcha ma’lum qismlari tayyor serial kodini manbaga qayta yozmaydi. Katalogdagi kod va posterning o‘zi video borligini bildirmaydi. Qismlari yetishmayotgan serial uchun avval chatdagi mavjud tugmalar tekshiriladi. Kerak bo‘lsa serial kodi qayta so‘raladi, avvaldan bor qismlar o‘tkazib yuboriladi. Yangi qismning manba ko‘rsatgan sifatlari bir urinishda yig‘iladi.

## Ikkinchi import hisobi

1. Owner importni to‘xtatadi. Mahalliy `.env` ichiga `IMPORT_SECOND_ID` sifatida ikkinchi Telegram hisobining raqamli ID’sini kiriting. U owner va birinchi admindan farq qilishi kerak.
2. `ImportSecond.cmd` ni oching. Ikkinchi hisob telefonidan QR’ni tasdiqlang. Render shu akkaunt nomidan Telegram’ga ulanish imkoniyatiga ega bo‘ladi. Yangi sessiya birinchisidan alohida shifrlanadi. Qo‘shimcha bot adminlari uchun `EXTRA_ADMIN_IDS` ro‘yxatini ishlating (aks holda ikkinchi hisobga botdagi boshqaruv huquqlari berilmaydi).
3. `/import` menyusida ikkala hisobni tekshirib, **Boshlash** tugmasini bosing. Bitta kodga tegishli barcha qismlar va sifatlarni bir hisob qayta ishlaydi. Masalan, 257 va 258 band bo‘lsa, bo‘shagan hisob 259 ni oladi. Ish uzilsa, keyingi ishga tushishda tugallanmagan kod qayta tekshiriladi.
4. Manbaga so‘rov oralig‘i va kutish muddati ikkala hisob uchun umumiy. Hisoblar mavjud javoblarni qayta ishlash va videoni uzatishni parallel bajaradi. Import to‘xtaganda dastur Telegram ulanishlarini yopadi. Mavjud Telegram sessiyalari saqlanadi.

## Mini App

Bosh sahifada videoli filmlar va seriallar birga chiqadi. Telefonda ikki ustun bor. Pastga tushganda navbatdagi 24 ta nom yuklanadi. «Kod ↓» tugmasi tartibni o‘zgartiradi.

Nota tugmasi «Qish oqshomi» kuyini yoqadi. Brauzer ovozni Web Audio orqali yaratadi. Ilova fonga o‘tganda musiqa to‘xtaydi. Qor va musiqa sozlamalari qurilmada saqlanadi.

## Windows’da ishga tushirish

1. Birinchi ishga tushirish uchun `.env.example` nusxasini `.env` nomi bilan saqlab, `BOT_TOKEN`, `ADMIN_ID` va Neon bergan `DATABASE_URL` qiymatlarini to‘ldiring. Python 3.12 bilan `KinoBot.cmd` faylini oching.
2. Vaqtinchalik HTTPS uchun `WEBAPP_URL` bo‘sh qoladi. Skript Cloudflare tunnelini ishga tushiradi. Yangi manzil Telegram menyusiga avtomatik yoziladi. Agar manzil endi yaratilgan bo‘lsa, DNS yangilanishi biroz vaqt olishi mumkin.
3. Telegram’da [Globus Media](https://t.me/Globus_Mediabot) botini ochib, `/start` yuboring. Eski xabardagi tugma oldingi manzilga ishora qilishi mumkin. Yangilangan «Kinolar» menyusini ishlating.
4. Kompyuter yoqilgan va internetga ulangan bo‘lsin. Bir vaqtda botning bitta nusxasi ishlasin.

## Kino qo‘shish

Katalogdagi 6012-kodli serialni qisqa `3` kodi bilan ham ochish mumkin. Bot mavjud qismlarning birinchisini yuboradi. Qolgan yuklangan qismlar pastdagi tugmalarda ko‘rinadi. Sifat tanlansa, keyingi qismda ham shu sifat bor bo‘lsa saqlanadi.

Telegram’da tayyor videolarni birgalikda tanlang va izohini saqlab, admin hisobidan botga forward qiling. Masalan, `🎬 Ajrashaman 2026`, `📺 720p`, `🔢 Kod: 9219` yozilgan video 9219-kodga birikadi. Serial izohida `4-qism` kabi raqam ham bo‘lsin. Sifat izohdan yoki standart balandlikdan olinadi. Bir kod, qism va sifatga ikkinchi video yozilmaydi.

Izohdan aniqlab bo‘lmasa, videoga javob qilib `/bind 3 4` yuboring. Bot uni 3-koddagi serialning 4-qismiga biriktiradi. Oddiy filmga `/bind 9262` yetarli. Keng ekranli filmning sifatini qo‘lda belgilash uchun `/bind 9219 1 720p` yozing. Telegram’da hujjat sifatida yuborilgan faylni galereyadan video qilib qayta yuboring.

Admin `/admin` orqali yo‘riqnomani ochadi. Faqat tarqatishga ruxsat berilgan videolarni yuboring. Har bir sifat va qism uchun tegishli faylni alohida yuboring. Video avtomatik ravishda boshqa sifatga aylantirilmaydi.

| Videoning izohi | Natija |
| --- | --- |
| `10001 Qish ertagi \| 1080p` | Yangi film yoki birinchi qism |
| `10001 Qish ertagi \| 720p` | Shu filmning ikkinchi sifati |
| `10001 Qish ertagi \| 720p \| 3` | 3-qism, 720p |
| `6012 - \| 1080p \| 3` | Katalogdagi 6012-kodga 3-qism qo‘shish |

Yangi filmga poster qo‘shish uchun izohning ikkinchi satriga ochiq HTTPS rasm manzilini, keyingi satrga tavsifni yozing. Yangi kod uchun 10000 dan katta bo‘sh raqam tanlash qulay. `/delete 10001` shu kodning barcha videolarini katalogdan o‘chiradi. UZMOVi’dan olingan film bo‘lsa, tashqi havola saqlanadi. Katalog yangilanishi 25 soniyagacha davom etishi mumkin.

## Ommaviy import

### Telegram tarixidan tanlab ko‘chirish

Oddiy forward uchun qo‘shimcha sozlama kerak emas. Katta arxiv uchun ixtiyoriy `transfer_videos.py` odatda ko‘rsatilgan bot yoki kanal tarixida mavjud, tarqatishga ruxsatli videolarni uzatadi. Himoyalangan, takroriy yoki kodi aniqlanmagan videolar o‘tkazib yuboriladi. Telegram fayllarni o‘z serverlari orasida uzatadi.

1. Bot ishlab turganida `python -m pip install -r requirements-transfer.txt` buyrug‘ini ishlating. Shaxsiy [Telegram API](https://my.telegram.org) ma’lumotlarini faqat mahalliy `.env` dagi `TG_API_ID` va `TG_API_HASH` maydonlariga kiriting. Tasdiqlash kodini faqat o‘z terminalingizda kiriting. Telegram sessiyasi tezkor xotirada turadi va yakunda yopiladi.
2. `python transfer_videos.py --source @arxiv_nomi --code 9219 --limit 200` so‘nggi 200 xabarda mos videolarni tekshiradi. Bu bosqichda video jo‘natilmaydi.
3. Natija to‘g‘ri bo‘lsa, buyruq oxiriga `--apply` qo‘shing. Barcha ruxsatli videolar uchun `--code 9219` o‘rnida `--all` ishlating. Har bir guruh bot bazasida tasdiqlangach navbatdagisi yuboriladi. To‘xtab qolsa, buyruqni qaytadan ishlatish mumkin.
4. `python transfer_videos.py --source @Zakirovs_ai --code 9219 --request --apply` shu filmning yetishmagan sifatlarini so‘raydi. `--request --all` faqat chat tarixidagi posterlarni tekshiradi. Neon katalogi bo‘yicha so‘rov yuborish uchun yuqoridagi worker ishlatiladi.

### Katalog va CSV

- `python genres.py` UZMOVi’dagi Hind kinolari, qo‘rqinchli filmlar va komediya sahifalaridan katalog filtrlarini to‘ldiradi. Dastur ishga tushganda va keyin har soatda UZMOVi’ning kunlik TOP 10 reytingini yangilaydi.

- `python sync_catalog.py --all` ochiq sayt xaritasidan filmlar va serial qismlarining sahifa manzillarini, ro‘yxatlardan posterlarni oladi. Mavjud video ID’lari saqlanadi. Batafsil ma’lumot birinchi ochishda olinadi.
- `python import_videos.py videos.csv` ustunlar va kodlarni tekshiradi. `python import_videos.py videos.csv --apply` mavjud kino kodlariga videolarni biriktiradi. Takroriy yozuvlar ustiga yozilmaydi. Telegram fayl ID’lari faqat shu bot uchun ishlaydi. CSV tekshiruvi videoning o‘zini Telegram’dan yuklab ko‘rmaydi.

```csv
code,part,quality,kind,file_id
6012,3,720p,video,TELEGRAM_FILE_ID
6012,3,1080p,video,OTHER_TELEGRAM_FILE_ID
```

`.env`, video fayllar, loglar va CSV fayllar Git’dan chiqarilgan. Chat yoki skrinshotda ko‘ringan kalitlarni yangilaganda yangi qiymatlarni `.env`ga qo‘yib botni qayta ishga tushiring.

[Telegram Mini Apps](https://core.telegram.org/bots/webapps) · [Telegram Bot API](https://core.telegram.org/bots/api) · [UZMOVi](https://uzmovi.net/) · [Render Blueprint](https://render.com/docs/blueprint-spec)


## Drama importi

Owner menyusidagi «Dramalar importi» yoki `/drama` orqali boshqariladi. «Boshlash» birinchi Telegram hisobini drama navbatiga o‘tkazadi. Ikki kino navbati saqlanadi. Drama navbati tugaganda yoki «To‘xtatish» bosilganda oldingi kino importi davom etadi. Umumiy kutish muddati saqlanadi.

Kanal e’lonlaridan olingan kodlar `gm_dramas` jadvalida turadi. Dastlabki to‘liq indeks uchun `python -c "from catalog import Store; from idub import index; index(Store(), full=True)"` ishlatiladi. Render ishga tushganda va har olti soatda kanalning so‘nggi ikki sahifasi hamda IDUB posterlari tekshiriladi. Sayt nomi aniq mos kelsa poster bog‘lanadi. Manba kodi 234 uchun mahalliy kod 8000234 bo‘ladi.

Video manbasi @Drama_tv_robot. Katalogdagi kutilgan barcha qismlar Telegram videosi sifatida bazaga birikkanda drama yig‘ilgan hisoblanadi. Nomi mos kelmagan, himoyalangan yoki yetishmagan video tekshiruvda qoladi. «Qayta urinish» tekshiruvdagi yozuvlarni navbatga qaytaradi. Import to‘xtagan bo‘lsa, «Boshlash»ni ham bosing.
