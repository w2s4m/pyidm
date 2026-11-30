# PyIDM

مدير تحميل كامل بملف بايثون واحد (`idm.py`) - Python 3.8+، بدون أي مكتبات خارجية.

A full download manager in a single Python file (`idm.py`) - Python 3.8+, zero dependencies.

## المميزات

- تحميل بأجزاء متوازية (multi-connection) مع إيقاف مؤقت واستكمال (حتى بعد إعادة التشغيل)
- طابور تحميلات مع حد أقصى للمتزامنة، وحد للسرعة، وإعادة محاولات
- واجهة ويب (عربي/English) وسطر أوامر
- روابط FTP، وبث HLS (.m3u8)، ومواقع فيديو عبر yt-dlp
- جدولة التحميلات بوقت محدد
- إضافة كروم تلتقط الروابط والتحميلات
- نافذة تطبيق سطح مكتب (Chrome/Edge app mode)

## الاستخدام

```
python idm.py serve --dir Downloads     -> http://127.0.0.1:8765
python idm.py app                       -> نافذة تطبيق (Chrome/Edge app mode)
python idm.py extension pyidm-extension -> بيكتب إضافة كروم (chrome://extensions > Developer mode > Load unpacked)
python idm.py get URL -n 8 -o DIR       -> سطر أوامر
```

فيديو (يوتيوب...): `pip install yt-dlp` (و `ffmpeg` للدمج)

ملف exe على ويندوز: `pip install pyinstaller` ثم `python -m PyInstaller --onefile --noconsole --name pyidm idm.py` (الناتج `dist\pyidm.exe`)

اختبارات (20 اختبار): `pip install pyftpdlib` ثم `python test_idm.py`

## الأمان (v3)

- توكن عشوائي لكل تثبيت بيتولد أول مرة ويتخزن بـ `~/.pyidm/token` (صلاحيات المالك فقط). كل مسارات الـ API لازم تحتويه (هيدر `X-PyIDM-Token`). صفحة الواجهة بتاخده تلقائياً.
- بيتحقق من Host (127.0.0.1/localhost فقط) ومن Origin (الواجهة نفسها وإضافة PyIDM فقط). ما في CORS مفتوح. السيرفر بيشتغل على localhost بس.
- الإضافة بتتولد مع ملف `config.js` فيه التوكن (لا تشاركه). أعد توليدها بعد تغيير البورت: `python idm.py extension DIR --port 8765`
- الملفات بتنحفظ داخل مجلد التحميل فقط (أسماء الملفات بتتنظف، والحذف والحالة بيرفضوا أي مسار خارجه).

## الواجهة

![PyIDM على الكمبيوتر](ui-desktop.png)

![PyIDM على الجوال](ui-phone.png)

## الرخصة

MIT - انظر [LICENSE](LICENSE).
