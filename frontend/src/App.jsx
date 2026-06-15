import { useState } from "react";
import { analyzePapers, generateMock, gradeAnswer, gradeImage, getStudyPlan, explainResult } from "./api";

const STEPS = ["Upload", "Analysis", "Mock Exam", "Grade", "Study Plan"];

export default function App() {
  const [step, setStep] = useState(0);

  // shared state across the flow
  const [analysis, setAnalysis] = useState(null);
  const [mock, setMock] = useState(null);
  // performance log: each graded answer -> { topic, awarded, max }
  const [history, setHistory] = useState([]);

  function recordResult(entry) {
    setHistory((h) => [...h, entry]);
  }

  return (
    <div className="app">
      <header className="header">
        <h1>
          <span className="logo">🧞</span> ExamGenie
        </h1>
        <p className="tag">Turn past questions into a smarter study plan — powered by Gemini.</p>
      </header>

      <nav className="steps">
        {STEPS.map((label, i) => (
          <button
            key={label}
            className={`step ${i === step ? "active" : ""} ${i < step ? "done" : ""}`}
            onClick={() => (i === 0 || analysis) && setStep(i)}
            disabled={i > 0 && !analysis}
          >
            <span className="step-num">{i + 1}</span>
            {label}
          </button>
        ))}
      </nav>

      <main className="main">
        {step === 0 && (
          <UploadStep
            onDone={(a) => {
              setAnalysis(a);
              setStep(1);
            }}
          />
        )}
        {step === 1 && analysis && (
          <AnalysisStep analysis={analysis} onMock={() => setStep(2)} />
        )}
        {step === 2 && analysis && (
          <MockStep
            analysis={analysis}
            mock={mock}
            setMock={setMock}
            onGrade={() => setStep(3)}
          />
        )}
        {step === 3 && (
          <GradeStep mock={mock} recordResult={recordResult} onPlan={() => setStep(4)} />
        )}
        {step === 4 && analysis && (
          <PlanStep analysis={analysis} history={history} />
        )}
      </main>

      <footer className="footer">
        AI: Google Gemini <code>gemini-2.5-flash</code> — vision OCR · pattern analysis · question generation · auto-grading · study planning
      </footer>
    </div>
  );
}

/* ----------------------------- Step 1: Upload ---------------------------- */
function UploadStep({ onDone }) {
  const [files, setFiles] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function run() {
    setError("");
    setLoading(true);
    try {
      const result = await analyzePapers(files);
      onDone(result);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="card">
      <h2>Upload past question papers</h2>
      <p className="muted">
        Add photos or PDFs of previous exams for one course. ExamGenie reads them, finds the
        recurring topics, and predicts what's likely next.
      </p>

      <label className="dropzone">
        <input
          type="file"
          accept="image/*,application/pdf"
          multiple
          onChange={(e) => setFiles(Array.from(e.target.files))}
        />
        <span>📄 Click to choose images / PDFs</span>
        {files.length > 0 && (
          <span className="filecount">{files.length} file(s) selected</span>
        )}
      </label>

      {files.length > 0 && (
        <ul className="filelist">
          {files.map((f) => (
            <li key={f.name}>{f.name}</li>
          ))}
        </ul>
      )}

      {error && <p className="error">{error}</p>}

      <button className="primary" disabled={!files.length || loading} onClick={run}>
        {loading ? "Analysing papers…" : "Analyse with AI →"}
      </button>
      {loading && <p className="muted small">Gemini is reading and finding patterns. This can take ~20–40s.</p>}
    </section>
  );
}

/* ---------------------------- Step 2: Analysis --------------------------- */
function AnalysisStep({ analysis, onMock }) {
  return (
    <section className="card">
      <h2>{analysis.course_guess}</h2>
      <p className="muted">{analysis.summary}</p>

      <h3>🔮 Predicted topics for the next exam</h3>
      <div className="grid">
        {analysis.predicted_topics.map((p, i) => (
          <div key={i} className={`predict ${p.likelihood}`}>
            <div className="predict-head">
              <strong>{p.topic}</strong>
              <span className={`badge ${p.likelihood}`}>{p.likelihood}</span>
            </div>
            <p className="small">{p.reason}</p>
            <p className="small sample">“{p.sample_question}”</p>
          </div>
        ))}
      </div>

      <h3>📊 Topic frequency across papers</h3>
      <div className="topics">
        {analysis.topics
          .slice()
          .sort((a, b) => b.frequency - a.frequency)
          .map((t, i) => (
            <div key={i} className="topic-row">
              <span className="topic-name">{t.name}</span>
              <span className="bar">
                <span
                  className={`bar-fill ${t.importance}`}
                  style={{ width: `${Math.min(100, t.frequency * 18 + 12)}%` }}
                />
              </span>
              <span className={`badge ${t.importance}`}>×{t.frequency}</span>
            </div>
          ))}
      </div>

      <details className="extracted">
        <summary>Show extracted questions ({analysis.extracted_questions.length})</summary>
        <ol>
          {analysis.extracted_questions.map((q, i) => (
            <li key={i}>
              <strong>{q.number}.</strong> {q.text}{" "}
              <span className="qtopic">[{q.topic}{q.marks ? `, ${q.marks} marks` : ""}]</span>
            </li>
          ))}
        </ol>
      </details>

      <button className="primary" onClick={onMock}>
        Generate a mock exam →
      </button>
    </section>
  );
}

/* ---------------------------- Step 3: Mock exam -------------------------- */
function MockStep({ analysis, mock, setMock, onGrade }) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [num, setNum] = useState(5);
  const [difficulty, setDifficulty] = useState("medium");

  async function run() {
    setError("");
    setLoading(true);
    try {
      const topics = analysis.predicted_topics.map((p) => p.topic);
      const result = await generateMock({
        course: analysis.course_guess,
        topics,
        numQuestions: num,
        difficulty,
      });
      setMock(result);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="card">
      <h2>Mock exam</h2>
      <div className="controls">
        <label>
          Questions
          <select value={num} onChange={(e) => setNum(Number(e.target.value))}>
            {[3, 5, 8, 10].map((n) => (
              <option key={n} value={n}>{n}</option>
            ))}
          </select>
        </label>
        <label>
          Difficulty
          <select value={difficulty} onChange={(e) => setDifficulty(e.target.value)}>
            <option value="easy">Easy</option>
            <option value="medium">Medium</option>
            <option value="hard">Hard</option>
          </select>
        </label>
        <button className="primary inline" disabled={loading} onClick={run}>
          {loading ? "Generating…" : mock ? "Regenerate" : "Generate"}
        </button>
      </div>

      {error && <p className="error">{error}</p>}

      {mock && (
        <div className="exam">
          <h3>{mock.title}</h3>
          <p className="muted">{mock.instructions}</p>
          {mock.questions.map((q) => (
            <div key={q.number} className="exam-q">
              <div className="exam-q-head">
                <strong>Q{q.number}</strong>
                <span className="qtopic">
                  {q.topic} · {q.type} · {q.marks} marks
                </span>
              </div>
              <p>{q.question}</p>
            </div>
          ))}
          <button className="primary" onClick={onGrade}>
            Answer a question & get graded →
          </button>
        </div>
      )}
    </section>
  );
}

/* ----------------------------- Step 4: Grade ----------------------------- */
function GradeStep({ mock, recordResult, onPlan }) {
  const firstQ = mock?.questions?.[0];
  const [mode, setMode] = useState("type"); // "type" | "photo"
  const [question, setQuestion] = useState(firstQ ? firstQ.question : "");
  const [topic, setTopic] = useState(firstQ ? firstQ.topic : "General");
  const [maxMarks, setMaxMarks] = useState(firstQ ? firstQ.marks : 10);
  const [answer, setAnswer] = useState("");
  const [photo, setPhoto] = useState(null);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  function pickQuestion(i) {
    const q = mock.questions[i];
    setQuestion(q.question);
    setMaxMarks(q.marks);
    setTopic(q.topic);
  }

  async function run() {
    setError("");
    setLoading(true);
    setResult(null);
    try {
      const r =
        mode === "photo"
          ? await gradeImage({ question, file: photo, maxMarks: Number(maxMarks) })
          : await gradeAnswer({ question, answer, maxMarks: Number(maxMarks) });
      setResult(r);
      recordResult({ topic, awarded: r.awarded_marks, max: r.max_marks });
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  const canSubmit = mode === "photo" ? !!photo : !!answer.trim();

  return (
    <section className="card">
      <h2>Grade my answer</h2>

      <div className="toggle">
        <button className={mode === "type" ? "on" : ""} onClick={() => setMode("type")}>
          ⌨️ Type answer
        </button>
        <button className={mode === "photo" ? "on" : ""} onClick={() => setMode("photo")}>
          📸 Snap handwritten answer
        </button>
      </div>

      {mock?.questions?.length > 0 && (
        <label className="block">
          Pick a question
          <select onChange={(e) => pickQuestion(Number(e.target.value))}>
            {mock.questions.map((q, i) => (
              <option key={q.number} value={i}>
                Q{q.number} — {q.topic} ({q.marks} marks)
              </option>
            ))}
          </select>
        </label>
      )}

      <label className="block">
        Question
        <textarea rows={3} value={question} onChange={(e) => setQuestion(e.target.value)} />
      </label>

      <ReadAloud text={question} label="Read question aloud" />

      {mode === "type" ? (
        <label className="block">
          Your answer
          <textarea
            rows={8}
            value={answer}
            placeholder="Write your answer here…"
            onChange={(e) => setAnswer(e.target.value)}
          />
        </label>
      ) : (
        <label className="dropzone small-drop">
          <input
            type="file"
            accept="image/*"
            onChange={(e) => setPhoto(e.target.files[0] || null)}
          />
          <span>📸 Photograph your handwritten answer & upload</span>
          {photo && <span className="filecount">{photo.name}</span>}
        </label>
      )}

      <label className="inline-field">
        Max marks
        <input
          type="number"
          min={1}
          value={maxMarks}
          onChange={(e) => setMaxMarks(e.target.value)}
        />
      </label>

      {error && <p className="error">{error}</p>}

      <button className="primary" disabled={loading || !canSubmit} onClick={run}>
        {loading ? "Grading…" : mode === "photo" ? "Read & grade my handwriting" : "Grade my answer"}
      </button>

      {result && (
        <div className="result">
          {result.transcribed_answer && (
            <div className="transcript">
              <h4>📝 What Gemini read from your handwriting</h4>
              <p className="model-answer">{result.transcribed_answer}</p>
            </div>
          )}

          <div className="score">
            <span className="score-num">
              {result.awarded_marks}/{result.max_marks}
            </span>
            <span className="verdict">{result.verdict}</span>
          </div>

          <div className="feedback-cols">
            <div>
              <h4>✅ Strengths</h4>
              <ul>{result.strengths.map((s, i) => <li key={i}>{s}</li>)}</ul>
            </div>
            <div>
              <h4>🔧 Improvements</h4>
              <ul>{result.improvements.map((s, i) => <li key={i}>{s}</li>)}</ul>
            </div>
          </div>

          <h4>📘 Model answer</h4>
          <p className="model-answer">{result.model_answer}</p>

          <VoiceExplain question={question} result={result} />

          <button className="primary" onClick={onPlan}>
            Build my study plan →
          </button>
        </div>
      )}
    </section>
  );
}

/* ----------------------------- Read aloud -------------------------------- */
function ReadAloud({ text, label = "Read aloud" }) {
  const [speaking, setSpeaking] = useState(false);

  const supported = typeof window !== "undefined" && "speechSynthesis" in window;

  function toggle() {
    if (speaking) {
      window.speechSynthesis.cancel();
      setSpeaking(false);
      return;
    }

    const utter = new SpeechSynthesisUtterance(text);
    utter.rate = 1;
    utter.onend = () => setSpeaking(false);
    utter.onerror = () => setSpeaking(false);
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utter);
    setSpeaking(true);
  }

  if (!supported) return null;

  return (
    <div className="voice-explain">
      <button className="voice-btn" disabled={!text?.trim()} onClick={toggle}>
        {speaking ? "⏹ Stop" : `🔊 ${label}`}
      </button>
    </div>
  );
}

/* --------------------------- Voice explanation --------------------------- */
function VoiceExplain({ question, result }) {
  const [script, setScript] = useState("");
  const [loading, setLoading] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [error, setError] = useState("");

  const supported = typeof window !== "undefined" && "speechSynthesis" in window;

  async function toggle() {
    if (speaking) {
      window.speechSynthesis.cancel();
      setSpeaking(false);
      return;
    }

    setError("");
    let text = script;
    if (!text) {
      setLoading(true);
      try {
        const r = await explainResult({
          question,
          awardedMarks: result.awarded_marks,
          maxMarks: result.max_marks,
          verdict: result.verdict,
          strengths: result.strengths,
          improvements: result.improvements,
          modelAnswer: result.model_answer,
        });
        text = r.script;
        setScript(text);
      } catch (e) {
        setError(e.message);
        setLoading(false);
        return;
      }
      setLoading(false);
    }

    const utter = new SpeechSynthesisUtterance(text);
    utter.rate = 1;
    utter.onend = () => setSpeaking(false);
    utter.onerror = () => setSpeaking(false);
    window.speechSynthesis.cancel();
    window.speechSynthesis.speak(utter);
    setSpeaking(true);
  }

  if (!supported) return null;

  return (
    <div className="voice-explain">
      <button className="voice-btn" disabled={loading} onClick={toggle}>
        {loading ? "🧠 Your AI tutor is thinking…" : speaking ? "⏹ Stop" : "🔊 Hear your AI tutor explain this"}
      </button>
      {error && <p className="error">{error}</p>}
      {script && <p className="muted small voice-script">{script}</p>}
    </div>
  );
}

/* --------------------------- Step 5: Study plan -------------------------- */
function computeWeakTopics(analysis, history) {
  // Aggregate score ratio per topic from graded answers.
  const agg = {};
  for (const h of history) {
    if (!agg[h.topic]) agg[h.topic] = { sum: 0, n: 0 };
    agg[h.topic].sum += h.max ? h.awarded / h.max : 0;
    agg[h.topic].n += 1;
  }
  const weak = Object.entries(agg)
    .filter(([, v]) => v.sum / v.n < 0.6)
    .map(([t]) => t);

  if (weak.length) return weak;
  // Fallback: use the high/medium-likelihood predicted topics.
  return analysis.predicted_topics
    .filter((p) => p.likelihood !== "low")
    .map((p) => p.topic);
}

function PlanStep({ analysis, history }) {
  const weakTopics = computeWeakTopics(analysis, history);
  const [examDate, setExamDate] = useState("");
  const [hours, setHours] = useState(2);
  const [plan, setPlan] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function run() {
    setError("");
    setLoading(true);
    try {
      const r = await getStudyPlan({
        course: analysis.course_guess,
        weakTopics,
        examDate,
        hoursPerDay: Number(hours),
      });
      setPlan(r);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="card">
      <h2>📈 Your personalised study plan</h2>

      <div className="weakbox">
        <strong>Focus topics</strong>
        <p className="muted small">
          {history.length
            ? "Based on where you lost marks while practising."
            : "Based on the predicted exam topics (grade some answers to personalise further)."}
        </p>
        <div className="chips">
          {weakTopics.map((t, i) => (
            <span key={i} className="chip">{t}</span>
          ))}
        </div>
      </div>

      <div className="controls">
        <label>
          Exam date
          <input type="date" value={examDate} onChange={(e) => setExamDate(e.target.value)} />
        </label>
        <label>
          Hours/day
          <input
            type="number"
            min={0.5}
            step={0.5}
            value={hours}
            onChange={(e) => setHours(e.target.value)}
          />
        </label>
        <button className="primary inline" disabled={loading || !examDate} onClick={run}>
          {loading ? "Building…" : "Build plan"}
        </button>
      </div>

      {error && <p className="error">{error}</p>}

      {plan && (
        <div className="plan">
          <p className="muted">{plan.overview}</p>
          <div className="timeline">
            {plan.days.map((d) => (
              <div key={d.day} className="day">
                <div className="day-head">
                  <span className="day-num">Day {d.day}</span>
                  <span className="day-date">{d.date}</span>
                  <span className="day-dur">{d.duration_hours}h</span>
                </div>
                <strong>{d.focus}</strong>
                <div className="chips">
                  {d.topics.map((t, i) => (
                    <span key={i} className="chip small">{t}</span>
                  ))}
                </div>
                <ul>{d.activities.map((a, i) => <li key={i}>{a}</li>)}</ul>
              </div>
            ))}
          </div>

          {plan.tips?.length > 0 && (
            <div className="tips">
              <h4>💡 Tips</h4>
              <ul>{plan.tips.map((t, i) => <li key={i}>{t}</li>)}</ul>
            </div>
          )}
        </div>
      )}
    </section>
  );
}
