# AvtoQuiz — Telegram bot + Android ilova (boshlang‘ich integratsiya)

## Hozir tayyorlangan
- Asosiy Telegram bot kodi va aynan u import qiladigan `akademik_v6.py`, `grafika_v6.py`, `shakllar.py`, `tolov.py` modullari.
- Botda `/appcode` orqali 5 daqiqalik, bir martalik Android kirish kodi.
- FastAPI backend: kod bilan kirish, sessiya, profil/hamyon va imkoniyatlar ro‘yxati.
- Kivy Android ilova: kirish oynasi va asosiy bo‘limlar menyusi.
- Buildozer konfiguratsiyasi.

## Muhim arxitektura
Telegram bot va FastAPI **bitta serverda**, bir xil `AVTOQUIZ_DB_PATH` SQLite bazasidan foydalanishi kerak. Android APK bazaga bevosita ulanmaydi; faqat HTTPS API bilan ishlaydi. SQLite faylini telefon va server o‘rtasida sinxronlash mumkin emas.

## Serverga o‘rnatish
1. `.env.example` nusxasini `.env` deb saqlang va yangi `BOT_TOKEN`, `ADMIN_ID`, `GEMINI_API_KEY` qiymatlarini kiriting.
2. `pip install -r requirements-bot.txt -r backend/requirements.txt`
3. Bot: `python AvtoQuiz3_FINAL_v7.py`
4. API (bot bilan bir xil ishchi katalog va DB yo‘li): `uvicorn backend.api:app --host 0.0.0.0 --port 8000`
5. API ni HTTPS reverse proxy ortiga qo‘ying. Ochiq internetda HTTP ishlatmang.

## Android APK
Linux kompyuter yoki Google Colab muhitida:
```bash
cd mobile
pip install buildozer
buildozer android debug
```
Buildozer birinchi marta Android SDK/NDK va p4a komponentlarini yuklaydi. APK `mobile/bin/` ichida paydo bo‘ladi.

APK qurishdan oldin `mobile/config.py` dagi `API_URL` ga haqiqiy HTTPS server manzilini yozing.

### GitHub Actions
1. Settings → Secrets and variables → Actions → Variables: `AVTOQUIZ_API_URL` = HTTPS server manzili.
2. Actions → AvtoQuiz APK → Run workflow.
3. Tayyor APK `AvtoQuiz-APK` artifact ichida bo‘ladi.

 Telefon Termuxida Buildozer/NDK yig‘ish ko‘pincha muammoli; Linux yoki Colab tavsiya qilinadi.

## Hozirgi cheklov
Bu birinchi integratsiya skeleti. Login, sessiya, profil/hamyon ko‘rinishi va menyu ulangan. Quiz yaratish/ishlash, fayl yuklash, slayd/referat generatsiyasi, to‘lov va admin amallari hali mobil API endpointlariga to‘liq ko‘chirilmagan; Telegram botdagi mavjud oqimlar saqlangan. Ularni keyingi bosqichda bittalab API ga ulash va real serverda sinash kerak.
