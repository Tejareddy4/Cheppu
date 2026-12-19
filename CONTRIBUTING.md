# Contributing to Cheppu

Thanks for helping. Cheppu is built for people who find government paperwork hard, so every change should keep it simple for them.

## Before you start

- Open an issue first for anything bigger than a small fix, so we can agree on the approach.
- Work on a branch from `main` and open a pull request. `main` deploys the live demo, so keep pull requests small and tested.
- Never commit keys, tokens, `.env` files or real citizens' data. Use the empty placeholders in `.env.example` and the demo data in the tests.

## Run it locally

See [Local development without Docker](README.md#local-development-without-docker). Without any AI keys, Cheppu runs in `MOCK_MODE`, so you can work on the flow, the UI and the office dashboard for free.

## Tests

```bash
cd backend && python -m pytest -q
cd ../frontend && npm test && npm run build
```

PDF tests need Chromium (`python -m playwright install chromium`).

## Good first areas

- New languages and better translations in `frontend/src/siteTranslations.json`
- More services, forms and routing words for other states (Admin → Services and Settings)
- Tests for citizen flows in other languages
- Accessibility checks for low-vision and first-time smartphone users

## Ground rules

- The office makes every decision. Cheppu prepares letters and forms; it never claims something was filed or approved unless the office confirmed it.
- Danger first: anything about live wires, gas, fire or collapse keeps the "call 112" behaviour.
- Mask identity numbers before anything is saved or logged.
