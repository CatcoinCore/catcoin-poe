import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError, type QuizState } from './api';
import {
  bootOnce,
  clearSession,
  CONNECTION_PROBLEM,
  enterCode,
  markStarted,
  type Boot,
  type Rules,
} from './session';
import { CodeEntry, Intro, QuestionView, ResultView, ReviewView } from './views';

type Screen =
  | { kind: 'loading' }
  | { kind: 'code'; notice: string | null }
  | { kind: 'intro' }
  | { kind: 'quiz'; state: QuizState };

export const QUIZ_TITLE = (import.meta.env.VITE_QUIZ_TITLE ?? '').trim() || 'Quiz';

export default function App() {
  const [screen, setScreen] = useState<Screen>({ kind: 'loading' });
  const [rules, setRules] = useState<Rules | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const token = useRef<string | null>(null);

  /** Runs one request and shows whatever state the server says we are in. */
  const run = useCallback(async (call: (token: string) => Promise<QuizState>) => {
    if (!token.current) return;
    setBusy(true);
    setNotice(null);
    try {
      setScreen({ kind: 'quiz', state: await call(token.current) });
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        clearSession();
        token.current = null;
        setScreen({ kind: 'code', notice: error.message });
      } else if (error instanceof ApiError && error.status === 409) {
        // The question closed on the server first (usually: time ran out).
        try {
          setScreen({ kind: 'quiz', state: await api.state(token.current) });
        } catch {
          setNotice(CONNECTION_PROBLEM);
        }
      } else {
        setNotice(error instanceof ApiError ? error.message : CONNECTION_PROBLEM);
      }
    } finally {
      setBusy(false);
    }
  }, []);

  const begin = useCallback(
    (boot: Boot) => {
      if (boot.kind === 'needCode') {
        setScreen({ kind: 'code', notice: boot.notice });
        return;
      }
      token.current = boot.token;
      setRules(boot.rules);
      if (boot.started) {
        // The clock is already running: go straight back to the quiz.
        void run(api.state);
      } else {
        setScreen({ kind: 'intro' });
      }
    },
    [run],
  );

  useEffect(() => {
    let cancelled = false;
    void bootOnce().then((boot) => {
      if (!cancelled) begin(boot);
    });
    return () => {
      cancelled = true;
    };
  }, [begin]);

  /** Returns an error message to show next to the code field, or null on success. */
  const submitCode = async (code: string): Promise<string | null> => {
    try {
      begin(await enterCode(code));
      return null;
    } catch (error) {
      return error instanceof ApiError ? error.message : CONNECTION_PROBLEM;
    }
  };

  const start = () => {
    markStarted();
    void run(api.state);
  };

  let body;
  if (screen.kind === 'loading') {
    body = (
      <p className="muted center" role="status">
        Loading the quiz…
      </p>
    );
  } else if (screen.kind === 'code') {
    body = <CodeEntry notice={screen.notice} onSubmit={submitCode} />;
  } else if (screen.kind === 'intro') {
    body = <Intro rules={rules} busy={busy} onStart={start} />;
  } else if (screen.state.phase === 'question') {
    const question = screen.state.question;
    body = (
      <QuestionView
        // A new visit to a question gets a fresh countdown and selection.
        key={`${question.position}:${question.time_used_ms}`}
        question={question}
        busy={busy}
        onAnswer={(selected) => void run((t) => api.answer(t, question.position, selected))}
      />
    );
  } else if (screen.state.phase === 'review') {
    body = (
      <ReviewView
        review={screen.state.review}
        busy={busy}
        onReopen={(position) => void run((t) => api.reopen(t, position))}
        onSubmit={() => void run(api.submit)}
      />
    );
  } else {
    body = <ResultView result={screen.state.result} />;
  }

  return (
    <main className="shell">
      <header className="brand">{QUIZ_TITLE}</header>
      {notice && (
        <div className="notice" role="alert">
          <span>{notice}</span>
          {screen.kind === 'quiz' && (
            <button type="button" className="link" disabled={busy} onClick={() => void run(api.state)}>
              Retry
            </button>
          )}
        </div>
      )}
      {body}
    </main>
  );
}
