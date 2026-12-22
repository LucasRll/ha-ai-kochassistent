# <img src="kochassistent/icon.png" alt="" width="40" align="center"> Kochassistent for Home Assistant

> **Note:** This project is 100% AI-generated. Claude (Anthropic) wrote the code, the user interface and the documentation. A human only defined the requirements and tested the result.

> **Language:** The app's interface, its recipe suggestions and its settings are in **German**. Claude is told to write the recipes in German with German units.

[![CI](https://github.com/LucasRll/ha-ai-kochassistent/actions/workflows/ci.yml/badge.svg)](https://github.com/LucasRll/ha-ai-kochassistent/actions/workflows/ci.yml)

A Home Assistant app that suggests vegan dishes based on the ingredients you have at home. Claude searches the web for recipes, and the app shows the cooking steps. It can also connect to Tandoor Recipes: the app searches your own collection first, and you can save good suggestions there.

## Features

- **Pantry** management, with suggestions while you type (ingredients you used before, foods from Tandoor, a built-in list)
- **Barcode scanner** with a live camera view: scan a product, its name is looked up in [Open Food Facts](https://world.openfoodfacts.org) and shows a warning if the product is not vegan (needs Home Assistant on https, e.g. via Nabu Casa)
- **Filters:** type (cooking, baking, cold), taste (savory, sweet), time, servings, and whether to use only what you have or allow buying extras
- **Suggestions** from Claude with web search: strictly vegan, with source, time, difficulty and missing ingredients
- **Cooking view** with an ingredient list (have / need to buy), steps you can tick off, and a screen that stays on while you cook
- **Cache:** detailed recipes are kept for 7 days, so opening them again costs nothing
- **Shopping list:** one tap puts missing ingredients on a Home Assistant to-do list of your choice (no duplicates)
- **Tandoor 2.x:** finds your own recipes that match your pantry and saves Claude's recipes with a keyword and an image
- Light and dark mode, built for phones, runs through Home Assistant Ingress (also via Nabu Casa)

## Requirements

- Home Assistant OS or Supervised (apps are required)
- An API key from the [Claude Console](https://platform.claude.com). You pay per use: one round of suggestions with web search costs about 10–15 cents, and one detailed recipe costs about 1–3 cents. We recommend setting a spending limit there.
- Optional: Tandoor Recipes 2.x with an API token (Settings → API, scope "read write")

## Installation

1. In Home Assistant, go to **Settings → Apps → App store → ⋮ (top right) → Repositories**, paste `https://github.com/LucasRll/ha-ai-kochassistent` and add it.
2. Reload the page. **Kochassistent** appears at the bottom. Open it and select **Install**. The first build takes 1–2 minutes.
3. On the **Configuration** tab, enter your Claude API key and save.
4. **Start** the app and turn on **Show in sidebar**.

## Configuration

| Option | Default | Description |
|---|---|---|
| Claude API key | – | Key from the Claude Console |
| Model | `claude-sonnet-5-5` | Claude model to use |
| Number of suggestions | 4 | 3–5 dishes per request |
| Max web searches | 3 | Limits cost and waiting time |
| Pantry basics | Salt, pepper, oil … | Always treated as available |
| Web search for full recipe | off | Re-reads the original source for the detailed recipe |
| Tandoor URL | – | e.g. `http://192.168.1.50:8002`; leave empty to turn Tandoor off |
| Tandoor API token | – | From Tandoor: Settings → API, scope "read write" |
| Tandoor keyword | `KI-Vorschlag` | Added to every recipe saved from the app |
| Shopping list | – | To-do entity for missing ingredients, e.g. `todo.shopping_list`; leave empty to turn this off |

## Tandoor

When Tandoor is set up:

- **Ideen holen** ("get ideas") first searches your Tandoor collection for recipes that use as many pantry ingredients as possible. They are shown under "Aus eurer Sammlung" ("from your collection"). Claude gets the list of these matches and suggests different dishes.
- In the cooking view of a Claude suggestion there is a **In Tandoor speichern** ("save to Tandoor") button. The recipe is saved with its ingredients, steps, source, an image from the source (if Tandoor finds one) and the keyword. If a recipe with the same name already exists, no duplicate is created.

## Project structure

```
kochassistent/
├── config.yaml          App definition (Ingress, options)
├── Dockerfile           Python 3.13 Alpine, no extra dependencies
├── icon.png, logo.png Icon and logo shown in Home Assistant (sources in assets/*.svg)
├── apparmor.txt         AppArmor profile (only Python, /app read-only, /data, network)
├── translations/        Labels for the options (de/en)
└── app/
    ├── server.py        HTTP server, REST API, storage in /data
    ├── cook.py          Prompts, response validation
    ├── claude.py        Claude Messages API including web search
    ├── tandoor.py       Tandoor 2 API: search, read recipes, save
    ├── homeassistant.py Home Assistant API: to-do list for missing ingredients
    ├── ingredients.py   Built-in ingredient list for suggestions
    ├── openfoodfacts.py Product lookup by barcode (Open Food Facts API v2)
    └── static/          User interface (HTML/CSS/JS)
        └── vendor/zxing/ zxing-wasm 3.1.9 (MIT), unmodified, for barcode decoding on iPhone
```

## Continuous integration

A GitHub Actions workflow (`.github/workflows/ci.yml`) runs on every push and pull request:

- **Python:** Ruff (`ruff.toml`), mypy and a smoke test that starts the server
- **JavaScript:** ESLint (`eslint.config.mjs`)
- **App config:** Home Assistant app linter for `config.yaml`
- **Docker:** builds the image and checks that the container answers

## Data and security

The app stores its data in `/data/kochassistent.json` (pantry, last suggestions) and cached recipes (7 days) in `/data/recipe_cache.json`. Both are included in Home Assistant backups.
The app only accepts requests through Home Assistant Ingress. It opens no ports, and the API keys never reach the browser. A custom AppArmor profile restricts the container to what the app needs.

The barcode scanner only uses the camera while the scanner is open and only inside the app (`Permissions-Policy: camera=(self)`). Camera images never leave the device: barcodes are decoded in the browser, and only the barcode number is sent to Open Food Facts. The decoder library is shipped with the app, nothing is loaded from third-party servers.

## License

MIT, see [LICENSE](LICENSE).
