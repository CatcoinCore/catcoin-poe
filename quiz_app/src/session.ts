import { api, ApiError, type SessionInfo } from './api';

// sessionStorage: survives a reload of this tab, gone when the tab closes.
const TOKEN_KEY = 'quiz_session';
const STARTED_KEY = 'quiz_started';
const RULES_KEY = 'quiz_rules';

export interface Rules {
  total: number;
  timeLimitSeconds: number;
  fullScoreSeconds: number;
}

export type Boot =
  | { kind: 'ready'; token: string; started: boolean; rules: Rules | null }
  // No session: ask for an access code. `notice` explains why, if there is a reason.
  | { kind: 'needCode'; notice: string | null };

export const CONNECTION_PROBLEM = 'Could not reach the quiz server. Check your connection and try again.';

/** Reads a one-time ticket from `#t=...` and removes it from the address bar. */
function takeTicketFromUrl(): string | null {
  const params = new URLSearchParams(window.location.hash.replace(/^#/, ''));
  const ticket = params.get('t');
  if (window.location.hash) {
    window.history.replaceState(null, '', window.location.pathname + window.location.search);
  }
  return ticket && ticket.trim() ? ticket.trim() : null;
}

function storedRules(): Rules | null {
  try {
    const raw = sessionStorage.getItem(RULES_KEY);
    return raw ? (JSON.parse(raw) as Rules) : null;
  } catch {
    return null;
  }
}

function remember(info: SessionInfo): Boot {
  const rules: Rules = {
    total: info.total,
    timeLimitSeconds: info.time_limit_seconds,
    fullScoreSeconds: info.full_score_seconds,
  };
  sessionStorage.setItem(TOKEN_KEY, info.session_token);
  sessionStorage.setItem(RULES_KEY, JSON.stringify(rules));
  if (info.started) sessionStorage.setItem(STARTED_KEY, '1');
  else sessionStorage.removeItem(STARTED_KEY);
  return { kind: 'ready', token: info.session_token, started: info.started, rules };
}

async function boot(): Promise<Boot> {
  const ticket = takeTicketFromUrl();

  if (ticket) {
    try {
      return remember(await api.startSession(ticket));
    } catch (error) {
      // A used or expired link is fine if this tab already has a session.
      if (!sessionStorage.getItem(TOKEN_KEY)) {
        return {
          kind: 'needCode',
          notice: error instanceof ApiError ? error.message : CONNECTION_PROBLEM,
        };
      }
    }
  }

  const token = sessionStorage.getItem(TOKEN_KEY);
  if (!token) return { kind: 'needCode', notice: null };
  return {
    kind: 'ready',
    token,
    started: sessionStorage.getItem(STARTED_KEY) === '1',
    rules: storedRules(),
  };
}

let bootPromise: Promise<Boot> | null = null;

/** Runs once per page load: a ticket can only be traded for a session once. */
export function bootOnce(): Promise<Boot> {
  bootPromise ??= boot();
  return bootPromise;
}

/** Trades an access code for a session. Throws ApiError with a message to show. */
export async function enterCode(code: string): Promise<Boot> {
  return remember(await api.startCodeSession(code));
}

export function markStarted(): void {
  sessionStorage.setItem(STARTED_KEY, '1');
}

export function clearSession(): void {
  sessionStorage.removeItem(TOKEN_KEY);
  sessionStorage.removeItem(STARTED_KEY);
  sessionStorage.removeItem(RULES_KEY);
}
