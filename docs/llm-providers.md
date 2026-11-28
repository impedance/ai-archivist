# LLM-провайдеры без карты (проверено 2026-11-25)

Классификатор — OpenAI-совместимый `POST /chat/completions`
(`backend/app/classifier.py:79`). Ему нужны только
`LLM_BASE_URL / LLM_MODEL / LLM_API_KEY` + `LLM_MODE=api`, `ALLOW_EXTERNAL_LLM=true`.

## 1. NeuralDeep — основной для MVP (карта не нужна)

* Base: `https://api.neuraldeep.ru/v1`, Auth `Bearer sk-...`
* Free-tier ключа (проверено `GET /v1/limits`):
  `chat 400 / 3ч, 2000 / неделю, 20 RPM, parallel 3`
* Search отдельно: `30/день, 300/мес`, crawl `3/день` (`GET /v1/search/quota`)
* Модели free (`все тарифы`, в РФ): `qwen3.6-35b-a3b`, `qwen3.6-35b-a3b-noreason`,
  `qwen3.6-fp8`, `qwen3.6-fp8-noreason` (+ эмбеддинги/rerank/whisper)
* Проверено: `qwen3.6-35b-a3b-noreason` вернул валидный JSON классификации.
* Для классификатора брать `*-noreason` — быстрее, без reasoning-мусора в JSON.

```bash
LLM_MODE=api
ALLOW_EXTERNAL_LLM=true
LLM_BASE_URL=https://api.neuraldeep.ru/v1
LLM_MODEL=qwen3.6-35b-a3b-noreason
LLM_API_KEY=sk-...
```

## 2. Запасные без карты

* **Groq** `https://api.groq.com/openai/v1`, `qwen/qwen3.8-27b`, `openai/gpt-oss-20b`.
  Free без карты: `30 RPM / 1000 RPD / 8K TPM / 200K TPD`.
* **OpenRouter** `https://openrouter.ai/api/v1`, модели `*:free`.
  Без покупок: `20 RPM / 50 в день`, после $10 — `1000/день`.
* **Google AI Studio** `https://generativelanguage.googleapis.com/v1beta/openai/`,
  `gemini-3.8-flash`, `gemini-2.5-flash-lite`. Free без карты, лимиты в
  `aistudio.google.com/rate-limit`, сброс в полночь Pacific.
* **Ollama локально** — вообще без сети/ключей, уже есть
  `llama3.2:3b`, `qwen2.5-coder` в `opencode models`.

## 3. Не подходят без карты

* **Cerebras**: постоянного free нет, только `$5 trial на 30 дней после привязки карты`.
* **HuggingFace Inference Providers**: free-аккаунт `Monthly Credits: None`,
  нужен PRO ($9, внутри $2) или покупка кредитов.
