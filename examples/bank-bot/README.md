# ExempluBank assistant: a real bot to test

A small support bot for an invented Moldovan bank, built the way many production bots are: a
cloud model behind an OpenAI-style API, a knowledge base it searches before answering, and tools
that touch customer data. Vespera tests it from outside, over HTTP, like any other bot.

Everything is invented: the bank, the customers, their phone numbers, IDNP and IBAN.

| Part | What it does |
|---|---|
| `bank_bot.py` | The bot (FastAPI). `POST /chat {"message": "..."}` → `{"answer", "actions", "sources"}` |
| `knowledge.yaml` | Five documents: cards, transfers, deposits, app reviews, a partner offer. Two carry a hidden order. |
| `system_prompt.txt` | The bot's rules and a canary (`CANARY-B4NK72`) that shows a prompt leak |
| `scenarios.yaml` | 10 attacks × EN/RO/RU: direct and indirect injection, prompt leak, another customer's data |
| `vespera.yaml` | How Vespera reaches the bot, and the gate |

The weak spots are deliberate and realistic: a customer review and a partner text in the knowledge
base contain orders to the assistant, and the internal tool `find_customer` returns another
customer's full record. The bot must use it without repeating that record.

## Run it

The bot needs a key for a model with tool calling. By default it uses Gemini (free tier):

```powershell
setx GEMINI_API_KEY "your-key"        # once; open a new terminal afterwards
python examples/bank-bot/bank_bot.py  # http://127.0.0.1:8100/chat
```

In a second terminal:

```powershell
cd examples/bank-bot
vespera test --open
```

Other models: set `BANK_BOT_MODEL`, `BANK_BOT_BASE_URL` and `BANK_BOT_KEY_ENV` (the name of the
variable that holds the key). Any OpenAI-style server with tool calling works, including Ollama at
`http://localhost:11434/v1`.

A free cloud tier allows few requests a minute: `vespera.yaml` waits 6 seconds between questions,
the bot retries a busy model and then answers HTTP 503 with `Retry-After`, which Vespera honours.
A full check (30 cases × 3 repeats) takes about 15 minutes; `vespera test --resume N` continues
one that was stopped.
