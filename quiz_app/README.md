# Catcoin Member Quiz

A small React app where registered Catcoin members take a timed quiz. It is
opened from the mobile app and talks only to the Catcoin backend
(`cat_poe_backend/routers/quiz.py`).

## How access works

1. In the mobile app, a signed-in member taps **Take the quiz**. The app asks the
   backend for a one-time ticket (`POST /v1/quiz/ticket`) and opens
   `https://<quiz host>/#t=<ticket>`.
2. This app reads the ticket from the URL fragment, removes it from the address
   bar and trades it for a quiz session (`POST /v1/quiz/session`).
3. Without a valid ticket there is no session and no questions.

The quiz app never sees the member's password, email or API tokens.

## Quiz rules (enforced by the backend)

- 20 random questions, one at a time, 30 seconds each.
- A correct answer earns the question's weight within 5 seconds, falling in a
  straight line to half the weight at 30 seconds. Wrong answers earn nothing.
- A question can be skipped, and is skipped automatically when its time runs
  out. After the last question the member can reopen any unanswered question
  and answer it before submitting. Time from every visit adds up.
- One attempt per member. Submitting is final.

Time is measured on the server, and correct answers never reach the browser.
The numbers above are backend settings (`QUIZ_*` in `cat_poe_backend/config.py`).

## Run locally

```bash
cp .env.example .env.local   # set VITE_API_BASE_URL to your backend
npm install
npm run dev                  # http://localhost:5173
```

The backend must allow this app's origin:

```
QUIZ_CORS_ORIGINS=http://localhost:5173
```

## Deploy

```bash
VITE_API_BASE_URL=https://your-backend npm run build
```

Serve `dist/` from any static host over HTTPS, then:

- backend: set `QUIZ_CORS_ORIGINS` to the quiz app's origin;
- mobile app: build with `--dart-define=QUIZ_URL=https://<quiz host>/`.

## Question bank (admin API)

Admins manage questions through the backend; the quiz opens once at least 20
are active.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/v1/admin/quiz/questions` | List questions, with active and required counts |
| `POST` | `/v1/admin/quiz/questions` | Create one |
| `POST` | `/v1/admin/quiz/questions/bulk` | Create up to 500 at once |
| `PUT` | `/v1/admin/quiz/questions/{id}` | Edit text, weight, active flag, options |
| `DELETE` | `/v1/admin/quiz/questions/{id}` | Delete, or deactivate if already used |
| `GET` | `/v1/admin/quiz/results` | Attempts ranked by score, then time |

```json
{
  "text": "What is 2 + 2?",
  "options": ["3", "4", "5"],
  "correct_index": 1,
  "weight": 2
}
```

A question that has appeared in a quiz keeps its options and correct answer;
deactivate it and create a new one instead.
