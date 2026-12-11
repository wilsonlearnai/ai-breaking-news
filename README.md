# AI 快讯 · breaking-news → Instagram

Every 5 minutes GitHub Actions runs `breaking/run.py`:

1. **watch.py** (code only) pulls 27 tech/AI-section feeds (list in `FEEDS`), groups the same story across outlets, scores it.
   Big global stories are ranked ahead of Malaysian ones. A story is "big" when **≥2 independent outlets** report it within 6 h and the score passes the bar
   (lower bar for Malaysia stories). **Fast lane:** a single fresh (≤2 h) report is enough when it comes from an
   official newsroom (OpenAI, Google/DeepMind, Nvidia, Microsoft, Meta) or Reuters and the headline is real news
   (launch, deal, model, ban…), not a customer story or event. Allegations never take the fast lane.
   Already-handled stories are skipped (`state/seen.json`).
2. **write.py** reads the open (non-paywalled) articles and asks Claude for the Mandarin slides as strict JSON,
   with every fact backed by a verbatim quote from the source.
3. **verify.py** (code only) holds the post if: a quote isn't really in the article, any number on the slides
   isn't in the sources, allegation language lacks a 指控/否认 label, a banned opinion/CTA phrase appears,
   or fewer than 2 outlets.
4. **assemble.py** puts the article's own photo behind the slides (credit 图片：<outlet>), renders with
   `build.py` in headless Chrome, writes the caption.
5. If it passed and `AUTO_POST` is `on`, **publish.py** posts the carousel to @news_beyondai.
6. **notify.py** opens a GitHub issue with the slides and status, so you get a phone/email alert.

Limits (repo variables): `MAX_PER_DAY` (default 6), `MIN_GAP_MIN` (default 45).

## Settings → Secrets and variables → Actions
| Name | Kind | What |
|---|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` | secret | writer runs on your Claude subscription: make it with `claude setup-token` on your laptop |
| `ANTHROPIC_API_KEY` | secret (optional) | only if you'd rather pay per call; when set it is used instead of the subscription |
| `TG_TOKEN` | secret | Telegram bot token from @BotFather |
| `TG_CHAT_ID` | secret | your Telegram id (message @userinfobot) |
| `WA_PHONE` | secret | your WhatsApp number, international format, e.g. +60123456789 |
| `WA_APIKEY` | secret | key the CallMeBot WhatsApp bot sends you |
| `IG_TOKEN` | secret | long-lived token for @news_beyondai |
| `IG_USER_ID` | secret (optional) | IG business account id |
| `AUTO_POST` | variable | `on` to post automatically; anything else = alert only |

Kill switch: set `AUTO_POST` to `off`, or disable the workflow in the Actions tab.

## Phone alerts
Each ready / held / error story is sent to Telegram (the slides as an album + headline, status, caption, issue link) and, if set up, a WhatsApp text via CallMeBot. Test: Actions → breaking-news → Run workflow → tick **wa_test**.
