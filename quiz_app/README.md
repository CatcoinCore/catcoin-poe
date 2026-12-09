# Quiz app

A small React app for a timed quiz. It talks only to the quiz endpoints of the
backend (`cat_poe_backend/routers/quiz.py`). There are two ways in:

| Who | How they get in | What they see |
| --- | --- | --- |
| Catcoin members | **Take the quiz** in the Catcoin app opens `https://<quiz host>/#t=<ticket>` | The quiz |
| People without a Catcoin account (e.g. school students) | An access code from the organiser, typed on the quiz page | The quiz |

**The quiz site itself never mentions Catcoin.** School students and other
non-members use it, so keep it that way: no Catcoin name, logo, links, colours
or rewards on this site, a neutral `VITE_QUIZ_TITLE`, and a host name that is
not a Catcoin one. Error messages a code holder can see are neutral too (the
backend tests check this).

## Members

1. A signed-in member taps **Take the quiz** in the Catcoin app. The app asks
   the backend for a one-time ticket (`POST /v1/quiz/ticket`) and opens the
   quiz with it in the URL fragment.
2. This app removes the ticket from the address bar and trades it for a quiz
   session (`POST /v1/quiz/session`).

The quiz app never sees the member's password, email or API tokens.

## Access codes (no account needed)

1. An admin generates numbered codes for a batch, such as one class:

   ```bash
   curl -X POST "$API/v1/admin/quiz/codes?format=csv"      -H "Authorization: Bearer $ADMIN_TOKEN" -H "Content-Type: application/json"      -d '{"batch": "School A - Class 7B", "count": 35, "valid_days": 14}'      -o class-7b-codes.csv
   ```

   The CSV has `batch,number,code`. **Codes are shown only in this response;**
   the backend keeps a keyed hash, not the code. Asking again for the same
   batch adds codes numbered after the existing ones.
2. The organiser hands one code to each participant and keeps the list of who
   got which number. No names or contact details reach the backend, so do not
   put names in the batch label either.
3. The participant opens the quiz site, types the code and plays. Typing the
   same code again resumes an unfinished quiz (e.g. after closing the tab);
   once submitted, the code is used up.
4. Results come back by batch and number:
   `GET /v1/admin/quiz/results?audience=code&batch=School A - Class 7B`.

Other code endpoints: `GET /v1/admin/quiz/codes` lists codes and their status
(unused, in progress, finished, expired, revoked); `DELETE
/v1/admin/quiz/codes/{id}` revokes one, ending any quiz in progress with it.
Code entry is rate-limited per IP (`QUIZ_CODE_ATTEMPTS_PER_10_MIN_IP`).

Members and code holders are ranked separately: `audience=member` (default) or
`audience=code`.

## Quiz rules (enforced by the backend)

- 20 random questions, one at a time, 30 seconds each.
- A correct answer earns the question's weight within 5 seconds, falling in a
  straight line to half the weight at 30 seconds. Wrong answers earn nothing.
- A question can be skipped, and is skipped automatically when its time runs
  out. After the last question the member can reopen any unanswered question
  and answer it before submitting. Time from every visit adds up.
- One attempt per member and per code. Submitting is final.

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
VITE_API_BASE_URL=/api VITE_QUIZ_TITLE="Science Quiz" npm run build
```

Serve `dist/` over HTTPS from a host that is not a Catcoin one. Two options for
reaching the API:

- **Recommended:** have that web server proxy `/api/` to the backend, as above.
  The browser then only talks to the quiz host, and no CORS setting is needed.
- Or set `VITE_API_BASE_URL` to the backend's address and add the quiz site's
  origin to `QUIZ_CORS_ORIGINS` on the backend. Participants' browsers then
  contact the Catcoin API host directly, which shows up in developer tools.

Then build the mobile app with `--dart-define=QUIZ_URL=https://<quiz host>/`.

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
