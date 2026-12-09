// Client for the quiz endpoints of the backend (cat_poe_backend/routers/quiz.py).
//
// The browser never holds anything that decides the score: correct answers stay
// on the server, and the time used for scoring is measured there too.

const BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/+$/, '');

export type QuestionStatus = 'CORRECT' | 'WRONG' | 'SKIPPED' | 'TIMED_OUT';

export interface Question {
  position: number;
  total: number;
  text: string;
  options: string[];
  time_limit_ms: number;
  remaining_ms: number;
  time_used_ms: number;
  revisit: boolean;
}

export interface ReviewItem {
  position: number;
  status: 'SKIPPED' | 'TIMED_OUT';
  time_used_ms: number;
}

export interface Review {
  total: number;
  answered: number;
  unanswered: ReviewItem[];
}

export interface QuestionResult {
  position: number;
  status: QuestionStatus;
  time_ms: number;
  weight: number;
  score: number;
}

export interface Result {
  score: number;
  max_score: number;
  total: number;
  correct: number;
  wrong: number;
  skipped: number;
  timed_out: number;
  total_time_ms: number;
  questions: QuestionResult[];
}

export type QuizState =
  | { phase: 'question'; question: Question }
  | { phase: 'review'; review: Review }
  | { phase: 'finished'; result: Result };

export interface SessionInfo {
  session_token: string;
  total: number;
  started: boolean;
  time_limit_seconds: number;
  full_score_seconds: number;
}

/** The server answered with an error status. `message` is safe to show. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

function readableDetail(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === 'string' && detail.trim()) return detail;
  return `Something went wrong (${status}). Please try again.`;
}

async function request<T>(
  path: string,
  options: { method?: 'GET' | 'POST'; body?: unknown; token?: string } = {},
): Promise<T> {
  const headers: Record<string, string> = {};
  if (options.body !== undefined) headers['Content-Type'] = 'application/json';
  if (options.token) headers.Authorization = `Bearer ${options.token}`;

  const response = await fetch(`${BASE}${path}`, {
    method: options.method ?? 'GET',
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    cache: 'no-store',
    credentials: 'omit',
    referrerPolicy: 'no-referrer',
  });

  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // Empty or non-JSON body; handled by the status check below.
  }
  if (!response.ok) throw new ApiError(response.status, readableDetail(body, response.status));
  return body as T;
}

export const api = {
  /** One-time link ticket, from the members' app. */
  startSession: (ticket: string) =>
    request<SessionInfo>('/v1/quiz/session', { method: 'POST', body: { ticket } }),

  /** Access code handed out by the organiser. */
  startCodeSession: (code: string) =>
    request<SessionInfo>('/v1/quiz/code-session', { method: 'POST', body: { code } }),

  state: (token: string) => request<QuizState>('/v1/quiz/state', { token }),

  /** `selectedOption: null` skips the question. */
  answer: (token: string, position: number, selectedOption: number | null) =>
    request<QuizState>('/v1/quiz/answer', {
      method: 'POST',
      token,
      body: { position, selected_option: selectedOption },
    }),

  reopen: (token: string, position: number) =>
    request<QuizState>('/v1/quiz/open', { method: 'POST', token, body: { position } }),

  submit: (token: string) => request<QuizState>('/v1/quiz/submit', { method: 'POST', token }),
};
