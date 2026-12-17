# עוזר AI לפניות תמיכה טכנית

פרויקט גמר בקורס מפתחי AI, האוניברסיטה העברית. עידן נויאס (לבד).

דמו חי: https://frontend-main-3ff4f949.up.railway.app

נציג תמיכה פותח פנייה, בעברית או באנגלית, על ArteriQ Workstation, תוכנה לניתוח דימות בחדרי צנתורים. המערכת מסווגת את הפנייה, מוצאת את הקטעים הרלוונטיים במדריכי התוכנה, וכותבת טיוטת תשובה בשפת הפנייה, עם שם מסמך ומספר עמוד לכל טענה. יש גם דשבורד למנהל הצוות: כמות פניות, עמידה ב-SLA, וכמה טיוטות ה-AI עזרו בפועל.

## למי זה ומה זה עושה

נציגי דרג 1 אצל ספק ציוד דימות רפואי מקבלים פניות מבתי חולים: תמונות שלא מגיעות ממכשיר הצנתור, שגיאת רישיון אחרי החלפת מחשב, קריסה באמצע פרוצדורה, כיול שנכשל. התשובה בדרך כלל נמצאת איפשהו במדריך שירות של 17 עמודים או ב-Release Notes, ולמצוא אותה לוקח זמן. האפליקציה שמה מול הנציג טיוטה ראשונה שמבוססת על המדריכים, והנציג מחליט מה לשלוח.

הממשק בעברית (מימין לשמאל) ועובד בטלפון ובמחשב:

| מסך | מה יש בו |
|---|---|
| תיבת פניות (`#/inbox`) | כל הפניות עם סטטוס, קטגוריה, דחיפות, פונה ונציג מטפל. חיפוש, סינון, מיון וכרטיסי ספירה. |
| פנייה (`#/ticket/<id>`) | הסיווג של ה-AI (אפשר לשנות), טיוטת התשובה עם עמודים, עורך תשובה, משוב "עזר / לא עזר", העברה לדרג 2 עם סיבה, היסטוריה, וקטעים קשורים מהמדריכים עם כפתור "הוספה לתשובה". |
| פנייה חדשה (`#/new`) | פרטי הפונה וטקסט הפנייה. תוך כדי הקלדה מופיעים קטעים מהמדריכים שאולי כבר פותרים את הבעיה. |
| מאגר ידע (`#/kb`) | חיפוש במדריכים, הקטע עם סעיף ועמוד, תצוגת העמוד המלא ופתיחת ה-PDF. |
| דשבורד (`#/dashboard`) | למנהל הצוות: פתוחות עכשיו, אחוז עמידה ב-SLA, זמן לתגובה ראשונה, שיעור העברה לדרג 2, גרף נפתחו מול נפתרו, פילוח לפי דחיפות, קטגוריה ובית חולים, טבלת נציגים, ואזור AI (כיסוי המדריכים, אחוז "עזר", דיוק הניתוב). לחיצה על כל מספר פותחת את תיבת הפניות בדיוק על הפניות שמאחוריו. אפיון: [docs/DASHBOARD_SPEC.md](docs/DASHBOARD_SPEC.md). |

בדמו החי יש כ-400 פניות דמו שנוצרו בקוד (מספרים `D001` והלאה), פרוסות על חצי שנה, כדי שלדשבורד יהיה מה להראות. הן מסומנות "דמו", לא נשלחות למודל, ומתג אחד מסתיר אותן.

## למה המוצר בדיוני

בהצעה שאושרה תכננתי לעבוד עם מדריכים ציבוריים של מוצר אמיתי. אין מדריך ציבורי של תוכנת צנתורים אמיתית שכולל פרק תקלות (יש רק תקצירי FDA 510(k), עלונים ומסמכי DICOM Conformance), ומידע ממקום העבודה שלי לא בא בחשבון. לכן מאגר הידע הוא מוצר בדיוני, ArteriQ Workstation 4.2 של החברה הבדיונית Northwind Cardio Imaging, שנכתב בעזרת AI ממידע ציבורי בלבד:

- `data/manuals/arteriq_user_and_service_guide.pdf`: מדריך משתמש ושירות, 17 עמודים, עם קודי שגיאה (AQ-xxx), פתרון תקלות וטבלת רמות חומרה.
- `data/manuals/arteriq_release_notes_4_2.pdf`: Release Notes, 5 עמודים, עם בעיות ידועות.

גם כל האנשים, בתי החולים, הטלפונים והמיילים באפליקציה בדיוניים (דומיינים `.example`, מספרים שלא יכולים להיות אמיתיים). פירוט: [docs/wiki/decisions.md](docs/wiki/decisions.md), סעיף 1.

## איך חלק ה-AI עובד

כל פנייה חדשה עוברת שלושה שלבים ב-`backend/app/rag.py`:

1. **סיווג.** קריאה אחת ל-Gemini מחזירה JSON בסכמה קבועה: אחת מ-8 קטגוריות, שאילתת חיפוש באנגלית (הפניות בעיקר בעברית, המדריכים באנגלית), עד 3 סעיפים במדריך שעשויים להסביר את התקלה, ועובדות על הפנייה: עד כמה העבודה נפגעה (none / partial / blocked), האם פרוצדורה רצה עכשיו, האם המדידות אולי שגויות, האם צריך שיקול דעת רפואי. הדחיפות מחושבת בקוד מהעובדות האלה, לפי טבלת החומרה של המדריך (סעיף 12.2). כשהמודל בחר את הרמה בעצמו, הוא נטה לרמה אחת גבוהה מדי.
2. **שליפה.** חיפוש היברידי על 113 קטעים (קטע לכל סעיף או שורת טבלה במדריך, כל אחד עם מספר העמוד שלו ב-PDF): embeddings של Gemini (`gemini-embedding-001`, דמיון קוסינוס על מערך numpy) יחד עם חיפוש מילים BM25 על השאילתה באנגלית ועל הטקסט המקורי, ממוזגים ב-reciprocal rank fusion. 6 הקטעים הראשונים ממשיכים, ואיתם הסעיפים שהסיווג בחר. חיפוש מילים מוצא מחרוזות מדויקות כמו `AQ-203`, ו-embeddings מוצאים ניסוחים שונים לאותו דבר ("נתקע" מול "קופא").
3. **תשובה.** קריאה שנייה ל-Gemini רואה רק את הקטעים האלה, ממוספרים `[c1]`, `[c2]` וכן הלאה. היא חייבת לענות בשפת הפנייה, לסמן כל טענה בקטע שהיא נשענת עליו, ולהחזיר מצב: `answered`, `partial`, `not_in_docs`, `needs_more_info` או `clinical`.

מה שומר על התשובות צמודות למדריכים:
- המקורות באים מהמטא-דאטה של הקטעים, אף פעם לא מהטקסט של המודל. השרת מחליף `[cN]` ב-"(User and Service Guide, p. 14)" לפי הקטע שהסימון מצביע עליו, כך שהמודל לא יכול להמציא עמוד.
- שאלה קלינית לא נענית. פנייה שדורשת שיקול דעת רפואי (מה המדידה אומרת על המטופל) מדלגת על קריאת התשובה ומקבלת תשובה קבועה שמפנה לרופא המטפל.
- כשהמדריכים לא עונים, המערכת אומרת את זה, מציעה להעביר לדרג 2, ומבקשת את מה שהתמיכה צריכה: קוד שגיאה, גרסה, מה המשתמש עשה.
- בדיקה שנייה לפני שמוותרים. אם הטיוטה אומרת "לא במסמכים", לא מצטטת כלום, או רק מבקשת פרטים, למרות שנשלפו קטעים רלוונטיים, קריאה נפרדת שופטת את הקטעים אחד אחד, והטיוטה נכתבת שוב עם אלה שעוזרים.
- סינון לפי מצב. הוראות שנכתבו לפרוצדורה פעילה לא נכנסות לתשובה כשהסיווג קבע שאין פרוצדורה.
- בדיקת שפה. טיוטה בכתב הלא נכון, עם משפטים באנגלית בתוך תשובה בעברית, או עם אותיות מאלפבית אחר, נדחית ונכתבת שוב (עד פעמיים).
- טקסט שהנציג כתב לא נדרס אף פעם. שגיאת מודל נשמרת על הפנייה עם כפתור "נסה שוב", והבקשה עצמה לא נכשלת.

מודלים: `gemini-3.5-flash-lite` לכתיבה, ו-`gemini-3.1-flash-lite` כגיבוי כשהמודל הראשי עמוס (503). הקריאות ל-Gemini עוברות ב-REST עם `httpx`, בלי SDK. תקרה יומית (`MAX_MODEL_CALLS_PER_DAY`, ברירת מחדל 400) שומרת על המכסה החינמית, כי לדמו אין התחברות.

בלי `GEMINI_API_KEY` האפליקציה עדיין עובדת, עם חיפוש מילים וסיווג ידני.

## ארכיטקטורה

```mermaid
flowchart LR
    agent([Support agent / manager]) --> fe["Frontend<br/>static SPA, plain JS<br/>Hebrew RTL"]
    fe -- REST --> be["Backend<br/>FastAPI"]
    be --> rag["RAG pipeline<br/>classify, retrieve, answer"]
    rag -- "generate JSON, embed" --> gem[(Google Gemini API)]
    rag --> kb["Knowledge base<br/>113 chunks, BM25 + vectors in memory"]
    be --> store["TicketStore<br/>reads from memory"]
    store -- "write-through" --> db[(Supabase Postgres)]
```

- שני services ב-Railway, כל אחד נבנה רק מהתיקייה שלו (`backend/`, `frontend/`), בשתי סביבות: `dev` (ענף `dev`) ו-`main` (ענף `main`, הדמו החי). `scripts/build_kb.py` מעתיק מ-`data/` את מה שכל service צריך, כי service לא רואה את שאר הריפו.
- Supabase Postgres שומר את הפניות, המשוב וההעברות לדרג 2, כדי שלא יימחקו כשהשרת החינמי נרדם. פרויקט אחד עם שתי סכמות: `dev` ו-`public` (של main), וכל אחת נכתבת על ידי role משלה שיכול לגעת רק בטבלאות שלו. אם אין חיבור למסד, האפליקציה עולה בזיכרון בלבד ו-`/health` מראה את זה. פירוט: [docs/wiki/database.md](docs/wiki/database.md).
- האינדקס של ה-embeddings לא נשמר. הוא נבנה מחדש מהמדריכים בכל הפעלה, ב-thread ברקע, ועד שהוא מוכן החיפוש הוא חיפוש מילים בלבד.
- SLA (`backend/app/sla.py`): שעון שרץ 24/7 ונעצר כשהפנייה ממתינה ללקוח. יעדים (תגובה ראשונה / פתרון): קריטית שעה / 8 שעות, גבוהה 4 שעות / 24 שעות, בינונית 8 שעות / 3 ימים, נמוכה 24 שעות / 5 ימים. הדשבורד ותיבת הפניות משתמשים באותו מודל סינון, כך שכל מספר בדשבורד מגיע עם שאילתת תיבת הפניות שמאחוריו, ובדיקה אוטומטית מוודאת שהספירות זהות.

הערות על כל רכיב וטבלת משתני הסביבה המלאה: [docs/wiki/architecture.md](docs/wiki/architecture.md).

### API

| Endpoint | מה |
|---|---|
| `GET /health` | מצב השרת, האם יש מודל, האם האינדקס מוכן, איפה נשמר (מסד או זיכרון) |
| `GET /meta` | נציגים, בתי חולים ומצבי תשובה לממשק |
| `GET /tickets`, `POST /tickets` | רשימה עם סינון; פנייה חדשה (מריצה את זרימת ה-AI) |
| `GET /tickets/{id}`, `PATCH /tickets/{id}` | קריאה; עדכון סטטוס, סיווג, תשובה, נציג מטפל |
| `POST /tickets/{id}/analyze` | הרצה או הרצה חוזרת של זרימת ה-AI |
| `POST /tickets/{id}/feedback`, `POST /tickets/{id}/escalate` | עזר / לא עזר; העברה לדרג 2 |
| `GET /dashboard`, `GET /stats` | מספרי הדשבורד; כרטיסי הספירה בתיבת הפניות |
| `GET /kb/search`, `GET /kb/docs`, `GET /kb/pages/{doc}/{page}` | חיפוש במאגר, רשימת מסמכים, עמוד מלא |

## טכנולוגיות

| חלק | מה נבחר |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic, uvicorn |
| AI | Google Gemini (כתיבה ו-embeddings) ב-REST, BM25, reciprocal rank fusion, numpy |
| Frontend | HTML, CSS וקובץ JS אחד, בלי framework ובלי שלב build |
| מסד נתונים | Supabase Postgres, psycopg 3 (SQL רגיל, בלי Supabase SDK) |
| אחסון בענן | Railway (Docker), סביבות `dev` ו-`main` |
| בדיקות | pytest: 107 בדיקות, בלי רשת, עם מודל מדומה |

המאגר הווקטורי הוא מערך numpy ולא ChromaDB כמו בתרגולים. עם 113 קטעים חיפוש מדויק לוקח מיקרו-שניות, ומסד וקטורי היה מוסיף תלות בלי להוסיף שום דבר אחר. להחליף ל-ChromaDB זה שינוי קטן ב-`VectorIndex` שב-`rag.py`. ראו [decisions.md](docs/wiki/decisions.md), סעיף 6.

## הרצה מקומית

צריך Python 3.12, ובשביל חלק ה-AI מפתח Gemini API מ-Google AI Studio.

```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example .env                                 # then fill in GEMINI_API_KEY
uvicorn app.main:app --reload --port 8000
```

בטרמינל שני:
```bash
cd frontend
python -m http.server 5500                              # open http://localhost:5500
```

כדי לנסות בלי מפתח, משאירים את `GEMINI_API_KEY` ריק ומריצים את ה-backend עם מודל מדומה שמחזיר תמיד אותן תשובות: `FAKE_MODEL=1 uvicorn app.main:app --port 8000`. בלי `DATABASE_URL` הפניות נשמרות בזיכרון, מתאפסות בכל הפעלה מחדש, ומתחילות מ-20 הפניות לדוגמה.

### בדיקות

מתוך `backend/`:
```bash
GEMINI_API_KEY= DATABASE_URL= python -m pytest -q        # 107 passed, 4 skipped
```
- הבדיקות מניחות שאין מודל ואין מסד נתונים. `app/main.py` טוען את `backend/.env`, אז עם מפתח אמיתי שם הבדיקות היו פונות ל-Gemini. הקידומת הריקה מונעת את זה, כי dotenv לא דורס משתנה שכבר מוגדר. ב-PowerShell: `$env:GEMINI_API_KEY=""; $env:DATABASE_URL=""; python -m pytest -q`.
- מריצים `python -m pytest` ולא `pytest` לבד. הבדיקות מייבאות את החבילה `app` מהתיקייה הנוכחית, ובסביבה וירטואלית חדשה `pytest` לבד לא מוצא אותה.
- 4 הבדיקות שמדלגות צריכות Postgres אמיתי (`TEST_DATABASE_URL`).

### מאגר הידע וההערכה

מתיקיית השורש של הריפו:
```bash
pip install -r scripts/requirements.txt
python scripts/build_kb.py                                      # after ANY change in data/
python scripts/eval.py --keyword-baseline                       # retrieval only, no key needed
GEMINI_API_KEY=... python scripts/eval.py --local [--set holdout] [--only T04,T17] [--md FILE]
```
התשובות הצפויות של פניות ההערכה נמצאות רק ב-`data/tickets/` ולא מגיעות לאפליקציה: `build_kb.py` מוריד אותן.

## הערכה

כל הרצה, פנייה אחרי פנייה: [docs/wiki/evaluation.md](docs/wiki/evaluation.md).

יש 47 פניות עם תשובה צפויה, וכל סט נכתב לפני שהורץ בפעם הראשונה:

| סט | פניות | מי כתב |
|---|---|---|
| פניות לדוגמה | T01-T20 (16 בעברית, 4 באנגלית) | AI, יחד עם המדריך |
| Held-out 1 | T21-T30 | עידן: קצרות ומציאותיות, בלי קודי שגיאה |
| Held-out 2-4 | T31-T35, H36-H47 | כותב Claude נפרד, שראה רק את תיאור המוצר ואת רשימת הנושאים במדריך |

המבחן הנקי הראשון היה Held-out 1, לפני כל תיקון שנעשה בעקבותיו: קטגוריה 80%, דחיפות 70%, ענה או העביר נכון 70%, מצטט עמוד צפוי 50%. אותה גרסה קיבלה על הפניות לדוגמה 100%, 95%, 95% ו-100%. הפניות לדוגמה היו קלות מדי: חיפוש מילים לבד מוצא עמוד צפוי בכל 18 הפניות שיש להן עמוד.

אחרי התיקונים (הרצה 10, כל 47 הפניות, 16.12.2026):

| סט | ענה או העביר נכון | מצטט עמוד צפוי | דחיפות מדויקת |
|---|---|---|---|
| פניות לדוגמה (20) | 19/20 | 16/16 (הרצה 5) | 19/20 |
| Held-out 1 (10) | 10/10 | 8/8 | 7/10 |
| Held-out 2 (5) | 5/5 | - | - |
| Held-out 3 (6) | 6/6 | 5/6 | - |
| Held-out 4 (6) | 6/6 | - | - |

"-" אומר שההרצה לא מדדה את זה. "ענה או העביר נכון" אומר שהאפליקציה ענתה כשהמדריך מכסה את הפנייה, ואמרה שהוא לא מכסה (והציעה להעביר) כשהוא לא.

כמה לסמוך על המספרים:
- התיקונים נכתבו אחרי שקראתי את התשובות ל-Held-out 1 ולחלק מהפניות של הכותב הנפרד, אז הן כבר לא מבחן נקי. **אף סט שלא נראה בכלל לא הורץ על הגרסה הסופית.**
- תשובות משתנות בין הרצות גם בלי שינוי בקוד (5 עד 8 פניות מחליפות מצב מהרצה להרצה), אז פנייה אחת היא רעש. הרצה 11, אחרי תיקוני השפה, יצאה נמוכה בפנייה אחת בשלושה מהתאים בטבלה.
- עוד פתוח: בפנייה שהמדריך לא מכסה, התשובה מוסיפה לפעמים משפט מילוי מסעיף שכן. הדחיפות בפניות שכתב אדם נכונה ב-7 מתוך 10. התיקון האחרון לאותיות ערביות בתוך מילים בעברית ממיר לפי צליל ומפספס חלק מהמילים.

## מגבלות ידועות

- אין התחברות. הנציג בוחר את שמו מרשימה קבועה של חמישה נציגים בדיוניים. במערכת אמיתית השם היה בא מההתחברות. כי הדמו ציבורי, השרת מגביל את מספר הקריאות למודל ביום ואת מספר הפניות האמיתיות (לא דמו) ל-300.
- שכבות חינמיות. Railway מרדים את ה-services כשאין שימוש, אז הבקשה הראשונה אחרי הפסקה איטית והאינדקס נבנה מחדש. Supabase משהה פרויקט חינמי אחרי בערך שבוע בלי פעילות, ואז האפליקציה עובדת בזיכרון עד שמשחזרים את הפרויקט ומפעילים מחדש את ה-backend ([database.md](docs/wiki/database.md)).
- מאגר ידע קטן ובדיוני: שני מסמכים, 22 עמודים. הגישה מיועדת לסט מדריכים אמיתי, אבל לא נבדקה על אחד.
- אין שביעות רצון לקוחות (CSAT) בדשבורד, כי אין נתוני סקר.

## מבנה הפרויקט

```
backend/
  app/
    main.py          endpoints, startup (provider, pipeline, store)
    rag.py           classify, hybrid retrieval, answer, second look, language check
    llm.py           Gemini over REST, fallback model, pacing, daily cap, FakeProvider
    kb.py            chunks + BM25, Hebrew-to-English glossary
    tickets.py       models, categories, agents, TicketStore (memory + write-through)
    db.py            Postgres access
    dashboard.py     shared filters, dashboard numbers, drill-down queries
    sla.py           SLA clock
    demo.py          ~400 fixed-seed demo tickets
    kb/              generated by scripts/build_kb.py, don't edit by hand
  db/schema.sql      database schema (applied as a Supabase migration)
  tests/             pytest suite
frontend/            index.html, app.js, style.css, config.js, manuals/ (PDFs)
data/
  manuals/           the two ArteriQ documents (markdown source + PDF)
  tickets/           sample and held-out tickets with expected answers
  eval/              logs of the Gemini evaluation runs
scripts/
  build_kb.py        builds the chunks and copies data to backend/ and frontend/
  eval.py            evaluation: keyword baseline, local run, deployed backend, logs
docs/
  PRD.md             product requirements
  DASHBOARD_SPEC.md  dashboard spec
  wiki/              project memory: architecture, database, decisions, evaluation, log
CLAUDE.md            working rules for the coding agent
```

## איך זה נבנה

האפליקציה נבנתה עם Claude Code כסוכן הקוד, לפי הכללים ב-[CLAUDE.md](CLAUDE.md): תכנון לפני כל שינוי, הרצת כל הבדיקות ומקרי קצה אחריו, סקירת אבטחה בכל שלב, ענף לכל פיצ'ר שמתמזג ל-`dev`, ושום דבר לא נכנס ל-`main` בלי אישור שלי. `docs/wiki/` הוא הזיכרון השוטף של הפרויקט: [log.md](docs/wiki/log.md) מתעד כל שלב, [decisions.md](docs/wiki/decisions.md) מה הוחלט ולמה, ו-[evaluation.md](docs/wiki/evaluation.md) כל הרצת הערכה, כולל אלה שהלכו רע.
