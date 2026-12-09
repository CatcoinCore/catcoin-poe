import { useEffect, useRef, useState } from 'react';
import type { Question, QuestionStatus, Result, Review } from './api';
import type { Rules } from './session';

function seconds(ms: number): string {
  return `${(ms / 1000).toFixed(1)}s`;
}

function duration(ms: number): string {
  const total = Math.round(ms / 1000);
  const minutes = Math.floor(total / 60);
  return minutes > 0 ? `${minutes}m ${total % 60}s` : `${total}s`;
}

function points(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(2).replace(/0$/, '');
}

const STATUS_LABEL: Record<QuestionStatus, string> = {
  CORRECT: 'Correct',
  WRONG: 'Wrong',
  SKIPPED: 'Skipped',
  TIMED_OUT: 'Out of time',
};

export function CodeEntry(props: {
  notice: string | null;
  onSubmit: (code: string) => Promise<string | null>;
}) {
  const [code, setCode] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!code.trim() || busy) return;
    setBusy(true);
    setError(await props.onSubmit(code));
    setBusy(false);
  };

  return (
    <section className="card">
      <h1>Enter your quiz code</h1>
      {props.notice && (
        <p className="notice-inline" role="status">
          {props.notice}
        </p>
      )}
      <p className="muted">
        Type the code you were given, for example ABCD-2345. If you were sent a quiz link
        instead, open that link again.
      </p>
      <form onSubmit={(e) => void submit(e)} noValidate>
        <label htmlFor="quiz-code" className="label">
          Quiz code
        </label>
        <input
          id="quiz-code"
          className="code-input"
          value={code}
          onChange={(e) => {
            setCode(e.target.value);
            setError(null);
          }}
          autoComplete="off"
          autoCapitalize="characters"
          autoCorrect="off"
          spellCheck={false}
          inputMode="text"
          maxLength={20}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? 'quiz-code-error' : undefined}
        />
        {error && (
          <p id="quiz-code-error" className="field-error" role="alert">
            {error}
          </p>
        )}
        <button type="submit" className="primary" disabled={busy || !code.trim()}>
          {busy ? 'Checking…' : 'Continue'}
        </button>
      </form>
    </section>
  );
}

export function Intro(props: { rules: Rules | null; busy: boolean; onStart: () => void }) {
  const { rules } = props;
  const total = rules?.total ?? 20;
  const limit = rules?.timeLimitSeconds ?? 30;
  const fast = rules?.fullScoreSeconds ?? 5;
  return (
    <section className="card">
      <h1>Before you start</h1>
      <ul className="rules">
        <li>
          {total} questions, one at a time, with {limit} seconds for each.
        </li>
        <li>
          Faster correct answers earn more: full points within {fast} seconds, dropping to half
          points at {limit} seconds.
        </li>
        <li>Wrong answers earn nothing, so there is no penalty for trying.</li>
        <li>
          You can skip a question. Skipped questions, and ones where the time ran out, come back at
          the end and can be answered before you submit. Time already spent on them still counts.
        </li>
        <li>You get one attempt. The clock starts as soon as you press Start.</li>
      </ul>
      <button type="button" className="primary" disabled={props.busy} onClick={props.onStart}>
        Start the quiz
      </button>
    </section>
  );
}

export function QuestionView(props: {
  question: Question;
  busy: boolean;
  onAnswer: (selected: number | null) => void;
}) {
  const { question, busy, onAnswer } = props;
  const [selected, setSelected] = useState<number | null>(null);
  const [remaining, setRemaining] = useState(question.remaining_ms);
  const timedOut = useRef(false);
  const answer = useRef(onAnswer);
  answer.current = onAnswer;

  // The countdown is for display only; the server keeps the time that counts.
  useEffect(() => {
    const deadline = performance.now() + question.remaining_ms;
    const tick = () => {
      const left = Math.max(0, deadline - performance.now());
      setRemaining(left);
      if (left <= 0 && !timedOut.current) {
        timedOut.current = true;
        answer.current(null);
      }
    };
    const timer = window.setInterval(tick, 100);
    return () => window.clearInterval(timer);
  }, [question.remaining_ms]);

  const locked = busy || timedOut.current;
  const secondsLeft = Math.ceil(remaining / 1000);
  const fraction = Math.min(1, remaining / question.time_limit_ms);

  return (
    <section className="card">
      <div className="progress-row">
        <span>
          Question {question.position + 1} of {question.total}
        </span>
        <span
          className={secondsLeft <= 5 ? 'clock urgent' : 'clock'}
          role="timer"
          aria-label={`${secondsLeft} seconds left`}
        >
          {secondsLeft}s
        </span>
      </div>
      <div className="bar" aria-hidden="true">
        <div className="bar-fill" style={{ width: `${fraction * 100}%` }} />
      </div>

      {question.revisit && (
        <p className="muted small">
          Second look: you already spent {seconds(question.time_used_ms)} on this question.
        </p>
      )}

      <h1 className="question">{question.text}</h1>

      <div className="options" role="radiogroup" aria-label="Answers">
        {question.options.map((option, index) => (
          <button
            // Options can repeat across questions but not within one.
            key={option}
            type="button"
            role="radio"
            aria-checked={selected === index}
            className={selected === index ? 'option selected' : 'option'}
            disabled={locked}
            onClick={() => setSelected(index)}
          >
            {option}
          </button>
        ))}
      </div>

      <div className="actions">
        <button type="button" className="secondary" disabled={locked} onClick={() => onAnswer(null)}>
          Skip
        </button>
        <button
          type="button"
          className="primary"
          disabled={locked || selected === null}
          onClick={() => onAnswer(selected)}
        >
          Answer
        </button>
      </div>
    </section>
  );
}

export function ReviewView(props: {
  review: Review;
  busy: boolean;
  onReopen: (position: number) => void;
  onSubmit: () => void;
}) {
  const { review, busy } = props;
  const [confirming, setConfirming] = useState(false);
  const left = review.unanswered.length;

  return (
    <section className="card">
      <h1>Review</h1>
      <p>
        You answered {review.answered} of {review.total} questions.{' '}
        {left === 0
          ? 'Submit to see your score.'
          : `${left} ${left === 1 ? 'is' : 'are'} still unanswered. You can answer them now or submit as it is.`}
      </p>

      {left > 0 && (
        <ul className="review-list">
          {review.unanswered.map((item) => (
            <li key={item.position}>
              <span>
                <strong>Question {item.position + 1}</strong>
                <span className="muted small">
                  {STATUS_LABEL[item.status]}, {seconds(item.time_used_ms)} used
                </span>
              </span>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => props.onReopen(item.position)}
              >
                Answer now
              </button>
            </li>
          ))}
        </ul>
      )}

      {confirming ? (
        <div className="confirm" role="alertdialog" aria-label="Submit the quiz">
          <p>
            {left > 0
              ? `Submit with ${left} unanswered ${left === 1 ? 'question' : 'questions'}? `
              : 'Submit your answers? '}
            This cannot be undone.
          </p>
          <div className="actions">
            <button type="button" className="secondary" disabled={busy} onClick={() => setConfirming(false)}>
              Go back
            </button>
            <button type="button" className="primary" disabled={busy} onClick={props.onSubmit}>
              Submit
            </button>
          </div>
        </div>
      ) : (
        <button type="button" className="primary" disabled={busy} onClick={() => setConfirming(true)}>
          Submit quiz
        </button>
      )}
    </section>
  );
}

export function ResultView(props: { result: Result }) {
  const { result } = props;
  const unanswered = result.skipped + result.timed_out;
  return (
    <section className="card">
      <h1>Your score</h1>
      <p className="score">
        {points(result.score)} <span className="muted">/ {points(result.max_score)}</span>
      </p>
      <dl className="stats">
        <div>
          <dt>Correct</dt>
          <dd>{result.correct}</dd>
        </div>
        <div>
          <dt>Wrong</dt>
          <dd>{result.wrong}</dd>
        </div>
        <div>
          <dt>Unanswered</dt>
          <dd>{unanswered}</dd>
        </div>
        <div>
          <dt>Time</dt>
          <dd>{duration(result.total_time_ms)}</dd>
        </div>
      </dl>

      <table className="breakdown">
        <thead>
          <tr>
            <th scope="col">#</th>
            <th scope="col">Result</th>
            <th scope="col" className="num">
              Time
            </th>
            <th scope="col" className="num">
              Points
            </th>
          </tr>
        </thead>
        <tbody>
          {result.questions.map((q) => (
            <tr key={q.position}>
              <td>{q.position + 1}</td>
              <td className={`status ${q.status.toLowerCase()}`}>{STATUS_LABEL[q.status]}</td>
              <td className="num">{seconds(q.time_ms)}</td>
              <td className="num">
                {points(q.score)} / {points(q.weight)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small center">Your result is saved. You can close this page.</p>
    </section>
  );
}
