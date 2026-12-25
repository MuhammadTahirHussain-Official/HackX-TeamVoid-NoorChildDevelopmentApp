# Noor

Noor helps parents in Pakistan play, talk and practise daily skills with their young child (ages 2 to 6) at home.
It works in **English, Urdu and Roman Urdu**, on a phone or a computer.

Made by **Team Void** as a non-commercial university project.

> **Noor does not diagnose and does not replace a doctor or therapist.** The activities and safety texts are samples
> that still need a clinical review. Please use made-up names and data only.

## What it does

- **One plan for both parents.** Each parent gives their own day, and Noor builds a weekly plan that fits both.
- **Something changed today?** A parent writes what happened (guests, tired, late). The AI compares the possible
  changes, including the other parent's free time, and suggests one. Nothing changes until the parent says yes.
- **Monthly review.** After four weeks, an AI model on your own computer looks at what worked and at the
  answers about the child, and the next plan uses it.
- **Reminders.** A parent is reminded 30 minutes before an activity and every 10 minutes once it is due. After 30 minutes without an answer, the other parent gets a kind note.
- **Assistant.** Answers questions from approved guides. Urgent words always show a fixed safety card, never AI text.
- **Week sheet.** The week and the steps of each activity as a coloured PDF.
- **District dashboard.** Shows group totals only, never a single family.

## How to start

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) and Git.

```bash
git clone https://github.com/MuhammadTahirHussain-Official/HackX-TeamVoid-NoorChildDevelopmentApp.git
cd HackX-TeamVoid-NoorChildDevelopmentApp
docker compose up -d
```

The first start takes a few minutes. Then open **http://localhost:5173** and choose "Create an account".
Email verification is off in this local setup, so a made-up email works.

To stop the app: `docker compose down`

## Turn on the AI (optional)

Without keys the app still works, but the assistant uses its approved texts and fixed rules instead of an AI model.

1. Copy `.env.example` to `.env`.
2. Add a key for at least one service, for example `GEMINI_API_KEY` or `GROQ_API_KEY`. Both offer free keys.
3. For the monthly review, install [Ollama](https://ollama.com), run `ollama pull qwen3:4b-instruct-2507-q4_K_M` and set
   `OLLAMA_BASE_URL=http://host.docker.internal:11434/v1`.
4. Run `docker compose up -d` again.

Never upload your `.env` file. Each parent must also allow the AI helper inside the app.

## Built with

| Part | Technology |
|---|---|
| App | SvelteKit, TypeScript, installable web app (PWA) |
| Server | Python, FastAPI, SQLAlchemy |
| Database | PostgreSQL with pgvector |
| Weekly plan | Google OR-Tools |
| AI | Gemini and Groq, with a local Qwen model through Ollama |
| Running it | Docker Compose, Caddy |

## Folders

| Folder | What is inside |
|---|---|
| `backend/` | Server, planner, AI helpers and database scripts |
| `frontend/` | The app's screens and texts |
| `content/` | Activities, safety rules, questions and consent texts |
| `infra/` | Web server, backup and deployment files |

## Privacy

- The child's name is removed before anything goes to an outside AI service.
- Chats are private to the parent who wrote them. The other parent sees only "busy" or "free" in a routine.
- The app never asks for photos, videos or the location of a child.

## License

MIT, see [LICENSE](LICENSE). The Urdu font has its own licence in `frontend/static/fonts/`.
