// Thin client for the ExamGenie backend.
const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

async function handle(res) {
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.clone().json();
      if (body.detail) detail = body.detail;
    } catch {
      const text = await res.text().catch(() => "");
      if (text && /ECONNREFUSED|proxy error|connect/i.test(text)) {
        detail = "Could not reach the backend. Make sure FastAPI is running on port 8123.";
      }
    }
    throw new Error(detail);
  }
  return res.json();
}

async function request(url, options) {
  try {
    return await fetch(url, options);
  } catch (error) {
    throw new Error(
      `Could not reach the backend. Make sure FastAPI is running on port 8123. ${error.message}`
    );
  }
}

export async function analyzePapers(files) {
  const form = new FormData();
  for (const f of files) form.append("files", f);
  return handle(await request(`${API_BASE}/api/analyze`, { method: "POST", body: form }));
}

export async function generateMock({ course, topics, numQuestions, difficulty }) {
  return handle(
    await request(`${API_BASE}/api/generate-mock`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        course,
        topics,
        num_questions: numQuestions,
        difficulty,
      }),
    })
  );
}

export async function gradeAnswer({ question, answer, maxMarks }) {
  return handle(
    await request(`${API_BASE}/api/grade`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, answer, max_marks: maxMarks }),
    })
  );
}

export async function gradeImage({ question, file, maxMarks }) {
  const form = new FormData();
  form.append("question", question);
  form.append("max_marks", String(maxMarks));
  form.append("file", file);
  return handle(await request(`${API_BASE}/api/grade-image`, { method: "POST", body: form }));
}

export async function explainResult({
  question,
  awardedMarks,
  maxMarks,
  verdict,
  strengths,
  improvements,
  modelAnswer,
}) {
  return handle(
    await request(`${API_BASE}/api/explain`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question,
        awarded_marks: awardedMarks,
        max_marks: maxMarks,
        verdict,
        strengths,
        improvements,
        model_answer: modelAnswer,
      }),
    })
  );
}

export async function getStudyPlan({ course, weakTopics, examDate, hoursPerDay }) {
  return handle(
    await request(`${API_BASE}/api/study-plan`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        course,
        weak_topics: weakTopics,
        exam_date: examDate,
        hours_per_day: hoursPerDay,
      }),
    })
  );
}
