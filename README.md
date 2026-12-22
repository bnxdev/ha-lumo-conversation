<picture>
    <source media="(prefers-color-scheme: dark)" srcset="custom_components/lumo_conversation/brand/dark_logo@2x.png">
    <img src="custom_components/lumo_conversation/brand/logo@2x.png" alt="Lumo Conversation for Home Assistant" height="128">
</picture>

# Proton Lumo Conversation for Home Assistant

A custom integration that adds [Proton Lumo](https://lumo.proton.me) as a conversation agent in Home Assistant, using the official [Lumo API](https://developer.proton.me/lumo-api/guides/get-started).

- Works as the conversation agent of an Assist pipeline (text and voice).
- Can control your home through the Assist API (tool calling).
- Streams replies, so speech starts before the answer is complete.
- Options for model, instructions, reasoning effort, Lumo's web search and a response token limit.
  
<img src="assets/example.jpg" alt="An Assist conversation answered by Lumo" width="420">

Lumo and the Lumo logo are trademarks of Proton. This project is not affiliated with or endorsed by Proton.

## Requirements

- Home Assistant 2025.8 or newer.
- A Lumo API key.
  - Create the key in Lumo under **API > API keys**. Usage is billed per token.
  - API access needs a Proton plan that includes it (Lumo Ultra, Proton Visionary, Lumo Professional or Proton Workspace Premium).

## Install

[![Open integration on my Home Assistant](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=bnxdev&repository=ha-lumo-conversation)

**Or manually:**

- Search "Proton Lumo Conversation" in the Marketplace (or HACS before Home Assistant 2026.11)
- OR, add this repository's URL to the Marketplace or HACS
- OR, copy `lumo_conversation` from the [latest release](https://github.com/bnxdev/ha-lumo-conversation/releases/latest) into `custom_components` and restart.

[Manual installation](docs/manual-installation.md): see the full installation instructions.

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

Lumo API keys expire (between 30 days and a year) but currently the API does not report when.

Therefore, you can optionally set an expiry date which will generate a warning (in **Settings > Repairs**) 14 days before the key expires, and again as an error 3 days before.

To replace the key or change its date at any time, choose **Reconfigure** from the integration's menu (leave the key empty to change only the date).

Otherwise, when a key expires an "Authentication expired" error will be shown in **Settings > Repairs**.

## More

- [Notes](docs/notes.md): which Lumo model to choose and an example of what it might cost.
- [Development](docs/development.md): setting up, linting, translating, testing and the Home Assistant releases each pull request is tested against.
- [Translations](docs/translations.md): the available languages and how to correct or add one.
- [Releases](https://github.com/bnxdev/ha-lumo-conversation/releases): what changed in each version.
