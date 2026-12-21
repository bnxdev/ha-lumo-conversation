<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="custom_components/lumo_conversation/brand/dark_logo@2x.png">
    <img src="custom_components/lumo_conversation/brand/logo@2x.png" alt="Lumo Conversation for Home Assistant" height="128">
  </picture>
</p>

<p align="center">
  <img src="assets/example.jpg" alt="An Assist conversation answered by Lumo" width="420">
</p>

# Proton Lumo Conversation for Home Assistant

A custom integration that adds [Proton Lumo](https://lumo.proton.me) as a conversation agent in Home Assistant, using the official [Lumo API](https://developer.proton.me/lumo-api/guides/get-started).

- Works as the conversation agent of an Assist pipeline (text and voice).
- Can control your home through the Assist API (tool calling).
- Streams replies, so speech starts before the answer is complete.
- Options for model, instructions, reasoning effort, Lumo's web search and a response token limit.

Lumo and the Lumo logo are trademarks of Proton. This project is not affiliated with or endorsed by Proton.

## Requirements

- Home Assistant 2025.8 or newer (tested on 2026.12).
- A Lumo API key.
  - Create the key in Lumo under **API > API keys**. Usage is billed per token.
  - API access needs a Proton plan that includes it (Lumo Ultra, Proton Visionary, Lumo Professional or Proton Workspace Premium).

## Install

[![Open integration on my Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=bnxdev&repository=ha-lumo-conversation)

### Or, search manually: 

**Marketplace on Home Assistant 2026.11 and later:**

1. Go to **Settings > Marketplace > Add from link**.
2. Paste this repository's URL.
3. Find "**Proton Lumo Conversation**" in the Marketplace list.
4. Install, and follow the "Set up" instructions below.

**HACS on Home Assistant 2026.10 and earlier:**

1. Go to **HACS > 3 dots top right > Custom repositories**.
2. Paste this repository's URL.
3. For "**Type**" select "**Integration**".
4. Find "**Proton Lumo Conversation**" in the store list.
5. Install, and follow the "Set up" instructions below.

### Or, upload directly:

1. Download `lumo_conversation.zip` from the [latest (or any) release](https://github.com/bnxdev/ha-lumo-conversation/releases/latest).
2. Extract and check you have a directory named `lumo_conversation` with files (such as `manifest.json`, `client.py`, ...) at the top level inside.
3. Copy `lumo_conversation` into the `custom_components` folder of your Home Assistant configuration.
4. Restart Home Assistant.
5. **Settings > Devices & services > Add integration** and find **Proton Lumo Conversation**.

## Set up

1. Go to **Settings > Devices & services > Add integration** and pick **Proton Lumo Conversation**.
2. Paste the API key (as generated in Lumo under **API > API keys**).
   - Optionally enter the day the key expires to get expiry notifications in Home Assistant.
3. Go to **Settings > Voice assistants**, open an assistant and choose **Proton Lumo Conversation** as its conversation agent.

Only entities exposed to Assist are visible to Lumo. Their names, areas and states are sent to Proton with each request.

Choose **Configure** on the integration to change:

| Option | Default | Notes |
| --- | --- | --- |
| Model | `lumo-lite` | The list comes from the API. `lumo-max` is more capable, slower and costs more. |
| Instructions | Home Assistant's default | Templates are supported. |
| Control Home Assistant | Assist | Clear it for a chat-only agent. |
| Reasoning effort | None | Higher levels are slower and cost more. |
| Web search | Off | Lets Lumo search the web on its side. |
| Maximum response tokens | Empty | Empty uses the model's own limit. |

### Key expiry

Lumo API keys expire (between 30 days to a year) but currently the API does not report when.

Therefore, you can optionally set an expiry date which will generate a warning (in **Settings > Repairs**) 14 days before the key expires, and again as an error 3 days before.

To replace the key or change its date at any time, choose **Reconfigure** from the integration's menu (leave the key empty to change only the date).

Otherwise, when a key expires an "Authentication expired" error will be shown in **Settings > Repairs**.

## Notes

The `lumo-lite` model works well for conversations, is much cheaper and - unless Proton is under heavy load - is quick to answer.

### Estimated cost

Using `lumo-lite` with 15 entities, weather and to-do lists, asking 10 questions (device control, forecast etc) results in this usage:

```
Uncached input: 11.2k
Cached input: 40.3k
Output: 638
Balance used: less than 0.01 credits
```

(As reported by Lumo on the "API Usage & Balance" page)

This is an example from my setup and only intended as a guide - your setup will differ!

## Translations

The integration is available in Chinese (Simplified), Czech, Danish, Dutch, English, French, German, Italian, Japanese, Korean, Norwegian, Polish, Portuguese, Portuguese (Brazil), Russian, Spanish and Swedish. Home Assistant picks the one that matches your language.

All but English were translated by machine, with the [Proton Translate API](https://developer.proton.me/translate-api), and have not been checked by a native speaker. To correct a text or add a language, [open a translation issue](https://github.com/bnxdev/ha-lumo-conversation/issues/new?template=translation.yml) or a pull request.

## Development

```sh
pip install -r requirements_test.txt
# Re-apply with versions that Home Assistant was shipped with (newer releases of HAs dependencies can break things).
pip install -r requirements_test.txt -c "$(python -c 'import homeassistant, pathlib; print(pathlib.Path(homeassistant.__file__).parent / "package_constraints.txt")')"
pytest
```

### Linting

```sh
pip install -r requirements_lint.txt
ruff check .
ruff format .
mypy
```

The settings are in [`pyproject.toml`](pyproject.toml), and the same checks run on each pull request.

### Translating

After changing a text in `translations/en.json`, the other languages are filled in with:

```sh
LUMO_API_KEY=pst_... python scripts/translate.py
```

Only texts that a language does not have yet are translated, so corrections made by hand are kept. A text whose English changed has to be removed from the other files first, or everything redone with `--all`. Add a language by naming it, such as `python scripts/translate.py fi`. This uses the credit of the key: about 4,000 characters for each language.

### Testing

Supply a Lumo API key in the `LUMO_API_KEY` environment variable to run the optional live tests.

### Reference

Each pull request is tested against these Home Assistant releases:

| Home Assistant | Python | Why |
| --- | --- | --- |
| 2025.8.3 | 3.13 | The oldest supported release, to catch use of anything newer releases added. |
| 2026.2.3 | 3.13 | The last release that runs on Python 3.13. Home Assistant 2026.3 and newer need Python 3.14. |
| Latest | 3.14 | The newest release the test package supports, to catch changes in Home Assistant itself. |

The rows are defined in [`validate.yml`](.github/workflows/validate.yml). 

The Python version each release needs is the `requires_python` field of the [`homeassistant` releases on PyPI](https://pypi.org/project/homeassistant/#history).
