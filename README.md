# עוזר AI לפניות תמיכה טכנית

פרויקט גמר, קורס מפתחי AI, האוניברסיטה העברית. עידן נויאס.

נציג תמיכה מדביק פנייה על תוכנת ניתוח דימות לחדרי צנתורים, והמערכת מחזירה נושא, דחיפות וטיוטת תשובה שמבוססת על המדריכים, עם הפניה לעמוד.

התוכנה (ArteriQ) והמדריכים שלה בדיוניים, ונכתבו בעזרת AI לצורך הפרויקט ממידע ציבורי בלבד.

## הרצה מקומית
```bash
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example .env     # ולמלא GEMINI_API_KEY
GEMINI_API_KEY= DATABASE_URL= pytest -q
uvicorn app.main:app --reload --port 8000
```
הבדיקות מניחות שאין מודל ואין מסד נתונים. `app/main.py` טוען את `backend/.env`, אז עם מפתח מלא שם `pytest` רגיל פונה ל-Gemini ובדיקה אחת נכשלת. הקידומת הריקה מונעת את זה, כי dotenv לא דורס משתנה שכבר מוגדר. ב-PowerShell: `$env:GEMINI_API_KEY=""; $env:DATABASE_URL=""; pytest -q`.

בטרמינל שני:
```bash
cd frontend
python -m http.server 5500
```
ולפתוח http://localhost:5500

## מה יש בממשק (16.12)
- **תיבת פניות**: כל הפניות עם סטטוס, קטגוריה ודחיפות, חיפוש, סינון ומיון, וכרטיסי ספירה למעלה.
- **מסך פנייה**: טקסט הפנייה, סיווג אוטומטי (אפשר לשנות ידנית), טיוטת תשובה מהמדריכים עם עמודים, עורך תשובה עם שמירה והעתקה, משוב "עזרו / לא עזרו", העברה לדרג 2 עם סיבה, היסטוריה, ובצד קטעים מהמאגר שקשורים לפנייה עם כפתור "הוספה לתשובה".
- **פנייה חדשה**: טופס, ותוך כדי הקלדה מוצגים קטעים מהמאגר שאולי כבר פותרים את הבעיה.
- **מאגר ידע**: חיפוש במדריכים עם קטע, סעיף ומספר עמוד, תצוגת העמוד המלא, פתיחת ה-PDF ותוכן עניינים.

## ה-RAG (16.12)
לכל פנייה: סיווג (קטגוריה, דחיפות ושאילתת חיפוש באנגלית) > חיפוש היברידי במדריכים (embeddings של Gemini יחד עם חיפוש מילים BM25) > טיוטת תשובה בשפת הפנייה, רק מתוך 6 הקטעים שנשלפו, עם עמוד לכל טענה. שאלה קלינית לא נענית ומועברת לרופא. כשהמדריכים לא עונים, המערכת אומרת את זה ומציעה להעביר לדרג 2. פירוט ב-`docs/wiki/architecture.md`.

בלי `GEMINI_API_KEY` האפליקציה עובדת בלי מודל: חיפוש מילים וסיווג ידני. הפניות נשמרות בזיכרון של השרת ומתאפסות בכל הפעלה מחדש.

## בדיקה מול 20 הפניות לדוגמה
```bash
python scripts/eval.py --keyword-baseline        # בלי מודל: רק איכות החיפוש
GEMINI_API_KEY=... python scripts/eval.py --local --judge --md docs/wiki/evaluation.md
```
התוצאות: `docs/wiki/evaluation.md`.

## מסד נתונים (16.12)
הפניות, המשוב וההעברות לדרג 2 נשמרים ב-Supabase (Postgres), ולכן לא נמחקים כשהשרת נרדם. בלי `DATABASE_URL` האפליקציה עובדת בזיכרון בלבד. פרטים: docs/wiki/database.md.

## מבנה
- `backend/` - FastAPI. ה-RAG ב-`app/rag.py` וב-`app/llm.py`. פניות: `GET/POST /tickets`, `GET/PATCH /tickets/{id}`, `POST /tickets/{id}/analyze`, `POST /tickets/{id}/feedback`, `POST /tickets/{id}/escalate`, `GET /stats`. מאגר ידע: `GET /kb/search`, `GET /kb/docs`, `GET /kb/pages/{doc}/{page}`. `GET /health`
- `frontend/` - אפליקציה בדף אחד (HTML, CSS ו-JS בלי framework), רספונסיבית, עם מצב כהה
- `scripts/build_kb.py` - בונה מ-`data/` את קבצי המאגר שה-backend וה-frontend צריכים (Railway בונה כל service מהתיקייה שלו בלבד, ולכן אין להם גישה ל-`data/`). מריצים אחרי כל שינוי במדריכים או בפניות לדוגמה: `pip install -r scripts/requirements.txt && python scripts/build_kb.py`
- `scripts/eval.py` - מודד את הזרימה מול 20 הפניות לדוגמה (קטגוריה, דחיפות, שליפה, ציטוט עמודים, מתי לא לענות)
- `data/` - שני מסמכי ArteriQ (PDF ומקור md) ו-20 פניות לדוגמה עם התשובה הצפויה
- `docs/` - PRD וזיכרון הפרויקט (wiki)
