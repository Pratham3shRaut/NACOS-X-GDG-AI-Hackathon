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
import asyncio
import sys
from io import BytesIO
from datetime import date

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from google import genai
from google.genai import types
from pydantic import BaseModel

try:
    from pypdf import PdfReader, PdfWriter
except ImportError:  # Keep image-only uploads working if deps are not installed yet.
    PdfReader = None
    PdfWriter = None

load_dotenv()

MODEL = "gemini-2.5-flash"
FRONTEND_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.getenv("FRONTEND_ORIGIN", "").split(",")
    if origin.strip()
]
ANALYZE_CHUNK_PAGES = max(1, int(os.getenv("ANALYZE_CHUNK_PAGES", "2")))
ANALYZE_CHUNK_FILES = max(1, int(os.getenv("ANALYZE_CHUNK_FILES", "1")))
ANALYZE_CHUNK_DELAY_SECONDS = max(0.0, float(os.getenv("ANALYZE_CHUNK_DELAY_SECONDS", "5")))
GEMINI_MAX_RETRIES = max(1, int(os.getenv("GEMINI_MAX_RETRIES", "4")))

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

# Vite dev server runs on 5173; allow it (and configured deployed frontends).
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin
        for origin in (
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:3000",
            *FRONTEND_ORIGINS,
        )
        if origin
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

SUPPORTED_IMAGE_TYPES = {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/heic", "image/heif"}


def _is_rate_limit_error(error: Exception) -> bool:
    text = str(error).lower()
    status = getattr(error, "status_code", None) or getattr(error, "code", None)
    return status == 429 or "429" in text or "rate limit" in text or "quota" in text


async def _structured_call(system: str, contents, schema) -> dict:
    """Call Gemini with a response schema and return the parsed dict."""
    last_error = None
    for attempt in range(GEMINI_MAX_RETRIES):
        try:
            response = await asyncio.to_thread(
                get_client().models.generate_content,
                model=MODEL,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    response_schema=schema,
                    temperature=0.4,
                ),
            )
            text = response.text
            if not text:
                raise HTTPException(status_code=502, detail="Empty response from the model.")
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                raise HTTPException(status_code=502, detail="Could not parse the model response.")
        except HTTPException:
            raise
        except Exception as e:  # google.genai raises its own error types
            last_error = e
            if not _is_rate_limit_error(e) or attempt == GEMINI_MAX_RETRIES - 1:
                break
            await asyncio.sleep(15 * (attempt + 1))

    raise HTTPException(status_code=502, detail=f"Gemini API error: {last_error}")


def _split_pdf_upload(item: dict) -> list[dict]:
    if item["content_type"] != "application/pdf" or PdfReader is None or PdfWriter is None:
        return [item]

    try:
        reader = PdfReader(BytesIO(item["data"]))
        total_pages = len(reader.pages)
        if total_pages <= ANALYZE_CHUNK_PAGES:
            return [item]

        chunks = []
        for start in range(0, total_pages, ANALYZE_CHUNK_PAGES):
            writer = PdfWriter()
            end = min(start + ANALYZE_CHUNK_PAGES, total_pages)
            for page_index in range(start, end):
                writer.add_page(reader.pages[page_index])
            output = BytesIO()
            writer.write(output)
            chunks.append(
                {
                    "data": output.getvalue(),
                    "content_type": "application/pdf",
                    "label": f"{item['label']} pages {start + 1}-{end}",
                }
            )
        return chunks
    except Exception:
        return [item]


def _chunk_uploads(items: list[dict]) -> list[list[dict]]:
    expanded = []
    for item in items:
        expanded.extend(_split_pdf_upload(item))

    chunks = []
    current = []
    for item in expanded:
        current.append(item)
        max_size = ANALYZE_CHUNK_FILES
        if item["content_type"] == "application/pdf":
            max_size = 1
        if len(current) >= max_size:
            chunks.append(current)
            current = []
    if current:
        chunks.append(current)
    return chunks


async def _analyze_chunk(chunk: list[dict], index: int, total: int) -> dict:
    labels = ", ".join(item["label"] for item in chunk)
    instruction = (
        f"This is chunk {index} of {total} from the uploaded past exam papers: {labels}.\n"
        "Extract every visible question from this chunk only. Identify topics and local "
        "patterns found in this chunk. Return the structured analysis for this chunk."
    )
    return await _structured_call(ANALYZE_SYSTEM, _parts_from_uploads(chunk, instruction), AnalyzeResult)


async def _merge_analyses(chunk_results: list[dict]) -> dict:
    if len(chunk_results) == 1:
        return chunk_results[0]

    compact_results = json.dumps(chunk_results, ensure_ascii=False)
    instruction = (
        "Merge these chunk-level analyses from the same course into one final exam analysis. "
        "Deduplicate repeated questions, combine topic frequencies, and make final predictions "
        "from the full pattern across all chunks. Return only the final structured analysis.\n\n"
        f"{compact_results}"
    )
    return await _structured_call(ANALYZE_SYSTEM, instruction, AnalyzeResult)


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
        loaded.append(
            {
                "data": await f.read(),
                "content_type": ctype,
                "label": f.filename or f"upload {len(loaded) + 1}",
            }
        )

    chunks = _chunk_uploads(loaded)
    chunk_results = []
    for index, chunk in enumerate(chunks, start=1):
        if index > 1 and ANALYZE_CHUNK_DELAY_SECONDS:
            await asyncio.sleep(ANALYZE_CHUNK_DELAY_SECONDS)
        chunk_results.append(await _analyze_chunk(chunk, index, len(chunks)))

    return await _merge_analyses(chunk_results)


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
    return await _structured_call(MOCK_SYSTEM, instruction, MockResult)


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
    return await _structured_call(GRADE_SYSTEM, instruction, GradeResult)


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
    return await _structured_call(GRADE_IMAGE_SYSTEM, parts, GradeImageResult)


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
    return await _structured_call(STUDY_PLAN_SYSTEM, instruction, StudyPlanResult)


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
    return await _structured_call(EXPLAIN_SYSTEM, instruction, ExplainResult)


@app.get("/api/health")
async def health():
    key_loaded = bool(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
    return {"status": "ok", "model": MODEL, "key_loaded": key_loaded}


@app.get("/api/diagnostics")
async def diagnostics():
    """Local setup checks that do not call Gemini."""
    key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    return {
        "status": "ok",
        "model": MODEL,
        "python": sys.executable,
        "key_loaded": bool(key),
        "pdf_support": PdfReader is not None and PdfWriter is not None,
        "analyze_chunk_pages": ANALYZE_CHUNK_PAGES,
        "analyze_chunk_files": ANALYZE_CHUNK_FILES,
        "gemini_max_retries": GEMINI_MAX_RETRIES,
    }
