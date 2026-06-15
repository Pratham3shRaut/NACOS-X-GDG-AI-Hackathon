# 🧞 ExamGenie — AI exam prep from past questions

**NACOS X GDG AI Hackathon submission.**

ExamGenie turns a stack of past exam papers into a personalized study plan. Snap photos
(or upload PDFs) of previous question papers and ExamGenie will:

1. **Read** every question using AI vision (OCR).
2. **Analyse** the recurring topics and rank them by how often they appear.
3. **Predict** the topics most likely to show up in the next exam.
4. **Generate** a realistic mock exam in the style of the real paper.
5. **Grade** your answers with marks, feedback, and a model answer.

It targets a real, specific pain point for Nigerian university students: the "past questions"
study ritual — but instead of just re-reading old papers, the AI finds the patterns and
quizzes you on what matters.

---

## 🧠 AI Integration

Everything is powered by **Google Gemini (`gemini-2.5-flash`)** through the official
`google-genai` Python SDK:

| Feature | How AI is used |
| --- | --- |
| **OCR** | Gemini's vision reads handwritten/printed questions from images & PDFs |
| **Topic analysis** | Gemini detects recurring topics and ranks importance across papers |
| **Exam prediction** | Gemini infers the most likely next-exam topics from the patterns |
| **Mock generation** | Gemini writes new exam questions in the paper's style |
| **Auto-grading** | Gemini scores answers and returns strengths, fixes, and a model answer |

All AI responses use **structured outputs** (`response_schema`) so the app renders reliable,
typed data instead of free text.

---

## 🏗️ Tech stack

- **Frontend:** React + Vite
- **Backend:** Python + FastAPI
- **AI:** Google Gemini (`gemini-2.5-flash`) — vision + structured outputs

---

## 🚀 Installation & Usage

### Prerequisites
- Python 3.10+
- Node.js 18+
- A Google Gemini API key — https://aistudio.google.com/apikey

### 1. Backend

```bash
cd backend
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS/Linux:
source .venv/bin/activate

pip install -r requirements.txt

# add your key
cp .env.example .env        # then edit .env and paste your key
# (Windows) copy .env.example .env

uvicorn main:app --reload --port 8123
```

The API runs at `http://localhost:8123` (health check: `http://localhost:8123/api/health`).

> Port 8123 is used because Docker/WSL often occupies the usual 8000 on Windows. If you change it, update the proxy target in `frontend/vite.config.js` to match.

### 2. Frontend

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. The Vite dev server proxies `/api` to the backend automatically.

---

## 📋 How to test (for judges)

1. Start both servers (above).
2. Open the app, upload 1–3 images/PDFs of past exam papers (any course).
3. Click **Analyse with AI** → see extracted questions, topic frequencies, and predictions.
4. Click **Generate a mock exam** → get fresh questions.
5. Go to **Grade**, type an answer, and get marks + feedback + a model answer.

> No past papers handy? A clear photo of any textbook's end-of-chapter questions works too.

---

## 📡 API reference

| Endpoint | Method | Body | Returns |
| --- | --- | --- | --- |
| `/api/analyze` | POST | multipart `files[]` (images/PDF) | extracted questions, topic stats, predictions |
| `/api/generate-mock` | POST | `{course, topics[], num_questions, difficulty}` | mock exam questions |
| `/api/grade` | POST | `{question, answer, max_marks}` | marks, feedback, model answer |
| `/api/health` | GET | — | service status |

---

## 👥 Team

- _Add team member names and roles here before submitting._

## 📄 License

MIT
