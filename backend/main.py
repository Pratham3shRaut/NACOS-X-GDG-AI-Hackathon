"""
ExamGenie backend — AI exam prep from past questions.

A single FastAPI service backed by Google Gemini (gemini-2.5-flash). Gemini's
vision does the OCR on uploaded past-question images/PDFs, then the same model
handles topic-pattern analysis, mock-exam generation, and answer grading.
Structured outputs (response_schema) guarantee clean JSON the React frontend
can render directly.
"""

import json
import os
from datetime import date

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from google.genai import types
from pydantic import BaseModel

load_dotenv()

MODEL = "gemini-2.5-flash"
FRONTEND_ORIGIN = os.getenv("FRONTEND_ORIGIN")

_client = None


def get_client():
    """Lazily build the Gemini client so the app starts even before a key is set."""
    global _client
    if _client is None:
        key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
        if not key:
            raise HTTPException(
                status_code=500,
                detail="GEMINI_API_KEY is not set. Add it to backend/.env and restart.",
            )
        _client = genai.Client(api_key=key)
    return _client


app = FastAPI(title="ExamGenie API")

# Vite dev server runs on 5173; allow it (and a couple of common fallbacks).
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin
        for origin in [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            FRONTEND_ORIGIN,
        ]
        if origin
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

SUPPORTED_IMAGE_TYPES = {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/heic", "image/heif"}


def _structured_call(system: str, contents, schema) -> dict:
    """Call Gemini with a response schema and return the parsed dict."""
    try:
        response = get_client().models.generate_content(
            model=MODEL,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_schema=schema,
                temperature=0.4,
            ),
        )
    except Exception as e:  # google.genai raises its own error types
        raise HTTPException(status_code=502, detail=f"Gemini API error: {e}")

    text = response.text
    if not text:
        raise HTTPException(status_code=502, detail="Empty response from the model.")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        raise HTTPException(status_code=502, detail="Could not parse the model response.")


def _parts_from_uploads(files, instruction: str):
    """Turn uploaded past-question files into Gemini content parts + a text prompt."""
    parts = []
    for f in files:
        media_type = "image/jpeg" if f["content_type"] == "image/jpg" else f["content_type"]
        parts.append(types.Part.from_bytes(data=f["data"], mime_type=media_type))
    parts.append(types.Part.from_text(text=instruction))
    return parts


# --------------------------------------------------------------------------- #
# 1. Analyze past questions: OCR + topic-pattern detection + prediction
# --------------------------------------------------------------------------- #

class ExtractedQuestion(BaseModel):
    number: str
    text: str
    marks: str = ""
    topic: str


class TopicStat(BaseModel):
    name: str
    frequency: int
    importance: str  # high | medium | low
    rationale: str


class PredictedTopic(BaseModel):
    topic: str
    likelihood: str  # high | medium | low
    reason: str
    sample_question: str


class AnalyzeResult(BaseModel):
    course_guess: str
    summary: str
    extracted_questions: list[ExtractedQuestion]
    topics: list[TopicStat]
    predicted_topics: list[PredictedTopic]


ANALYZE_SYSTEM = (
    "You are an exam-analysis expert helping a university student prepare. "
    "You are given photos or PDFs of past examination papers. Read every question "
    "(perform OCR on the images), identify the recurring topics across papers, judge "
    "which topics are most exam-worthy, and predict the topics most likely to appear "
    "in the next exam based on the patterns you see. For 'importance' and 'likelihood' "
    "use exactly one of: high, medium, low. Be specific and practical."
)


@app.post("/api/analyze")
async def analyze(files: list[UploadFile] = File(...)):
    if not files:
        raise HTTPException(status_code=400, detail="Upload at least one past-question file.")

    loaded = []
    for f in files:
        ctype = (f.content_type or "").lower()
        if ctype not in SUPPORTED_IMAGE_TYPES and ctype != "application/pdf":
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported file type '{ctype}'. Use PNG, JPG, WEBP, or PDF.",
            )
        loaded.append({"data": await f.read(), "content_type": ctype})

    instruction = (
        "These are past exam papers for one course. Extract the questions, analyse the "
        "topic patterns across them, and predict the most likely topics for the next exam. "
        "Return the structured analysis."
    )
    contents = _parts_from_uploads(loaded, instruction)
    return _structured_call(ANALYZE_SYSTEM, contents, AnalyzeResult)


# --------------------------------------------------------------------------- #
# 2. Generate a personalised mock exam from the analysis
# --------------------------------------------------------------------------- #

class MockRequest(BaseModel):
    course: str
    topics: list[str]
    num_questions: int = 5
    difficulty: str = "medium"  # easy | medium | hard


class MockQuestion(BaseModel):
    number: int
    topic: str
    marks: int
    type: str  # essay | short-answer | calculation | ...
    question: str


class MockResult(BaseModel):
    title: str
    instructions: str
    questions: list[MockQuestion]


MOCK_SYSTEM = (
    "You are an examiner. Create a realistic mock exam in the style of the student's past "
    "papers, focusing on the high-yield topics provided. Vary question types and assign marks."
)


@app.post("/api/generate-mock")
async def generate_mock(req: MockRequest):
    if not req.topics:
        raise HTTPException(status_code=400, detail="Provide at least one topic.")

    instruction = (
        f"Course: {req.course}\n"
        f"Focus topics: {', '.join(req.topics)}\n"
        f"Create {req.num_questions} {req.difficulty}-difficulty exam questions. "
        "Make them feel like the real paper, not generic textbook questions."
    )
    return _structured_call(MOCK_SYSTEM, instruction, MockResult)


# --------------------------------------------------------------------------- #
# 3. Grade a student's answer with feedback and a model answer
# --------------------------------------------------------------------------- #

class GradeRequest(BaseModel):
    question: str
    answer: str
    max_marks: int = 10


class GradeResult(BaseModel):
    model_config = {"protected_namespaces": ()}  # allow the field name `model_answer`

    awarded_marks: float
    max_marks: float
    verdict: str
    strengths: list[str]
    improvements: list[str]
    model_answer: str


GRADE_SYSTEM = (
    "You are a fair but rigorous university examiner. Grade the student's answer to the "
    "given question. Award marks out of the maximum, give specific, encouraging feedback, "
    "and provide a concise model answer the student can learn from."
)


@app.post("/api/grade")
async def grade(req: GradeRequest):
    if not req.answer.strip():
        raise HTTPException(status_code=400, detail="The answer is empty.")

    instruction = (
        f"Question (out of {req.max_marks} marks):\n{req.question}\n\n"
        f"Student answer:\n{req.answer}\n\n"
        "Grade it and return the structured feedback."
    )
    return _structured_call(GRADE_SYSTEM, instruction, GradeResult)


# --------------------------------------------------------------------------- #
# 4. Snap-and-grade: OCR + grade a HANDWRITTEN answer from a photo
# --------------------------------------------------------------------------- #

class GradeImageResult(BaseModel):
    model_config = {"protected_namespaces": ()}

    transcribed_answer: str
    awarded_marks: float
    max_marks: float
    verdict: str
    strengths: list[str]
    improvements: list[str]
    model_answer: str


GRADE_IMAGE_SYSTEM = (
    "You are a fair but rigorous university examiner. The image is a photo of a student's "
    "HANDWRITTEN answer. First transcribe exactly what the student wrote (OCR), then grade it "
    "out of the maximum marks. Give specific, encouraging feedback and a concise model answer. "
    "If the handwriting is unreadable in places, note that in the transcription."
)


@app.post("/api/grade-image")
async def grade_image(
    question: str = Form(...),
    max_marks: int = Form(10),
    file: UploadFile = File(...),
):
    ctype = (file.content_type or "").lower()
    if ctype not in SUPPORTED_IMAGE_TYPES and ctype != "application/pdf":
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file type '{ctype}'. Use a photo (PNG, JPG, WEBP) or PDF.",
        )
    data = await file.read()
    media_type = "image/jpeg" if ctype == "image/jpg" else ctype

    instruction = (
        f"This is a student's handwritten answer to the following question "
        f"(out of {max_marks} marks):\n{question}\n\n"
        "Transcribe the handwriting, then grade it and return the structured feedback."
    )
    parts = [
        types.Part.from_bytes(data=data, mime_type=media_type),
        types.Part.from_text(text=instruction),
    ]
    return _structured_call(GRADE_IMAGE_SYSTEM, parts, GradeImageResult)


# --------------------------------------------------------------------------- #
# 5. Personalised study plan from the student's weak topics
# --------------------------------------------------------------------------- #

class StudyPlanRequest(BaseModel):
    course: str
    weak_topics: list[str]
    exam_date: str  # ISO yyyy-mm-dd
    hours_per_day: float = 2


class StudyDay(BaseModel):
    day: int
    date: str
    focus: str
    topics: list[str]
    activities: list[str]
    duration_hours: float


class StudyPlanResult(BaseModel):
    overview: str
    days: list[StudyDay]
    tips: list[str]


STUDY_PLAN_SYSTEM = (
    "You are a study coach. Build a realistic, motivating day-by-day revision plan from today "
    "until the student's exam date, prioritising their weak topics and using spaced review so "
    "earlier topics are revisited. Keep each day concrete and achievable within the available time."
)


@app.post("/api/study-plan")
async def study_plan(req: StudyPlanRequest):
    if not req.weak_topics:
        raise HTTPException(status_code=400, detail="Provide at least one topic to focus on.")

    instruction = (
        f"Course: {req.course}\n"
        f"Today's date: {date.today().isoformat()}\n"
        f"Exam date: {req.exam_date}\n"
        f"Study time available: {req.hours_per_day} hours per day\n"
        f"Priority (weak) topics: {', '.join(req.weak_topics)}\n\n"
        "Create the day-by-day plan. Front-load the weakest topics, schedule spaced reviews, "
        "and leave the final day for a full mock + light review."
    )
    return _structured_call(STUDY_PLAN_SYSTEM, instruction, StudyPlanResult)


# --------------------------------------------------------------------------- #
# 6. Voice explanation: turn grading feedback into a spoken tutor script
# --------------------------------------------------------------------------- #

class ExplainRequest(BaseModel):
    model_config = {"protected_namespaces": ()}

    question: str
    awarded_marks: float
    max_marks: float
    verdict: str
    strengths: list[str]
    improvements: list[str]
    model_answer: str


class ExplainResult(BaseModel):
    script: str


EXPLAIN_SYSTEM = (
    "You are a warm, encouraging AI study tutor speaking directly to a student out loud. "
    "Turn their exam feedback into a short, natural spoken explanation (90-130 words): "
    "mention their score, praise what they did well, explain the main thing to improve, "
    "and give one quick tip drawn from the model answer. Use plain conversational language "
    "only - no bullet points, headers, markdown, or asterisks, since this will be read aloud "
    "by a text-to-speech voice."
)


@app.post("/api/explain")
async def explain(req: ExplainRequest):
    instruction = (
        f"Question: {req.question}\n"
        f"Score: {req.awarded_marks}/{req.max_marks}\n"
        f"Verdict: {req.verdict}\n"
        f"Strengths: {'; '.join(req.strengths)}\n"
        f"Improvements: {'; '.join(req.improvements)}\n"
        f"Model answer: {req.model_answer}\n\n"
        "Write the spoken explanation now."
    )
    return _structured_call(EXPLAIN_SYSTEM, instruction, ExplainResult)


@app.get("/api/health")
async def health():
    key_loaded = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
    return {"status": "ok", "model": MODEL, "key_loaded": key_loaded}
