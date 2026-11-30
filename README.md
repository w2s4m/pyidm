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
- **تطبيق سطح مكتب حقيقي (نافذة Qt)** بقائمة تحميلات وأشرطة تقدم وفلاتر وسحب وإفلات للروابط (`pyidm_gui.py`)

## الاستخدام

**ويندوز:** حمّل `pyidm.exe` من Releases وشغّله، بتفتح نافذة البرنامج مباشرة (بدون بايثون). أول مرة ممكن يطلع تحذير "ناشر غير معروف" لأن الملف غير موقّع: اضغط تشغيل. إذا صار خطأ بالتشغيل بينكتب بـ `%LOCALAPPDATA%\PyIDM\error.log` وبتطلع رسالة.

من الكود: `pip install -r requirements.txt` ثم `python pyidm_gui.py` لفتح النافذة.

```
python idm.py serve --dir Downloads     -> http://127.0.0.1:8765
python idm.py app                       -> نافذة تطبيق (Chrome/Edge app mode)
python idm.py extension pyidm-extension -> بيكتب إضافة كروم (chrome://extensions > Developer mode > Load unpacked)
python idm.py get URL -n 8 -o DIR       -> سطر أوامر
```

فيديو (يوتيوب...): `pip install -r requirements.txt` (بيثبت yt-dlp)، وكمان لازم `ffmpeg` على جهازك للدمج (صوت + صورة). `python idm.py tools` بيفحص إذا لقاهم.

**نسخة الـ exe على ويندوز فيها yt-dlp و ffmpeg جاهزين جواها**، ما بتحتاج تثبت شي. (حجم الملف أكبر بسبب ffmpeg.)

ملف exe على ويندوز: بينبني تلقائياً على GitHub Actions (Releases). وإذا بدك تبنيه بإيدك، شوف الأوامر بـ `.github/workflows/build-exe.yml` (بيحمل ffmpeg بنسخة LGPL وبيحطه بمجلد `bin`، وبعدين `python -m PyInstaller --onefile --windowed --name pyidm --icon icon.ico --collect-all yt_dlp --add-binary "bin\ffmpeg.exe;bin" --add-data "icon.ico;." pyidm_gui.py`).

اختبارات (22 اختبار): `pip install pyftpdlib PySide6-Essentials` ثم `python test_idm.py`

## الأمان (v3)

- توكن عشوائي لكل تثبيت بيتولد أول مرة ويتخزن بـ `~/.pyidm/token` (صلاحيات المالك فقط). كل مسارات الـ API لازم تحتويه (هيدر `X-PyIDM-Token`). صفحة الواجهة بتاخده تلقائياً.
- بيتحقق من Host (127.0.0.1/localhost فقط) ومن Origin (الواجهة نفسها وإضافة PyIDM فقط). ما في CORS مفتوح. السيرفر بيشتغل على localhost بس.
- الإضافة بتتولد مع ملف `config.js` فيه التوكن (لا تشاركه). أعد توليدها بعد تغيير البورت: `python idm.py extension DIR --port 8765`
- الملفات بتنحفظ داخل مجلد التحميل فقط (أسماء الملفات بتتنظف، والحذف والحالة بيرفضوا أي مسار خارجه).

## الواجهة

![نافذة التطبيق](ui-app.png)

![PyIDM على الكمبيوتر](ui-desktop.png)

![PyIDM على الجوال](ui-phone.png)

## الرخصة

كود PyIDM: MIT - انظر [LICENSE](LICENSE).

المكونات الخارجية (لها رخصها الخاصة، التفاصيل بـ [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)):

- **yt-dlp**: Unlicense (public domain). بيتحمل كحزمة بايثون من PyPI وبيتضمن جوا الـ exe.
- **ffmpeg**: بنستخدم نسخة **LGPL v3** (من BtbN/FFmpeg-Builds، بدون مكتبات GPL مثل x264/x265) وما بنضمّن نسخة GPL عشان رخصة المشروع تضل MIT. ملف الـ ffmpeg بينشغل كبرنامج منفصل (مو مدموج بالكود)، وبتقدر تبدله بنسختك: حطها بمجلد `bin` جنب `idm.py`، أو على PATH. ملاحظة: نسخة LGPL ما فيها ترميز H.264 بـ libx264، بس الدمج ونسخ الصوت/الصورة من يوتيوب بيشتغلوا عادي.
- **Qt for Python (PySide6)**: رخصة **LGPL v3** (مكتبات Qt الديناميكية، منفصلة داخل الـ exe وقابلة للاستبدال). المصدر: https://pypi.org/project/PySide6-Essentials/ و https://code.qt.io
- لو بتوزع الـ exe لغيرك، خلي ملف THIRD_PARTY_NOTICES.md معه.
