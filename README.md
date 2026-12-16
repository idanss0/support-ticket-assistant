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
pytest
uvicorn app.main:app --reload --port 8000
```
בטרמינל שני:
```bash
cd frontend
python -m http.server 5500
```
ולפתוח http://localhost:5500

## מבנה
- `backend/` - FastAPI: `GET /health`, `POST /tickets`
- `frontend/` - דף אחד, רספונסיבי
- `data/` - שני מסמכי ArteriQ (PDF ומקור md) ו-20 פניות לדוגמה עם התשובה הצפויה
- `docs/` - PRD וזיכרון הפרויקט (wiki)
