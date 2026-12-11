<picture>
  <source media="(prefers-color-scheme: dark)" srcset="custom_components/lumo_conversation/brand/dark_logo@2x.png">
  <img src="custom_components/lumo_conversation/brand/logo@2x.png" alt="Lumo AI" height="64">
</picture>

# Proton Lumo Conversation for Home Assistant

A custom integration that adds [Proton Lumo](https://lumo.proton.me) as a conversation agent in Home Assistant, using the official [Lumo API](https://developer.proton.me/lumo-api/guides/get-started).

- Works as the conversation agent of an Assist pipeline (text and voice).
- Can control your home through the Assist API (tool calling).
- Streams replies, so speech starts before the answer is complete.
- Options for model, instructions, reasoning effort, Lumo's web search and a response token limit.

## Requirements

- Home Assistant 2025.8 or newer (tested on 2026.12).
- A Lumo API key.
  - Create the key in Lumo under **API > API keys**. Usage is billed per token.
  - API access needs a Proton plan that includes it (Lumo Ultra, Proton Visionary, Lumo Professional or Proton Workspace Premium).

## Install

**Home Assistant 2026.11 and later:**

1. Go to **Settings > Marketplace > Add from link**.
2. Paste this repository's URL.
3. Find "**Proton Lumo Conversation**" in the Marketplace list.
4. Install, and follow the "Set up" instructions below.

**Home Assistant 2026.10 and earlier:**

1. Go to **HACS > 3 dots top right > Custom repositories**.
2. Paste this repository's URL.
3. For "**Type**" select "**Integration**"
4. 3. Find "**Proton Lumo Conversation**" in the store list.
4. Install, and follow the "Set up" instructions below.

**Manual:**

1. Copy `custom_components/lumo_conversation` into the `custom_components` folder of your Home Assistant configuration, then restart.

## Set up

1. Go to **Settings > Devices & services > Add integration** and pick **Proton Lumo Conversation**.
2. Paste the API key (as generated in Lumo under **API > API keys**).
3. Go to **Settings > Voice assistants**, open an assistant and choose **Proton Lumo Conversation** as its conversation agent.

Choose **Configure** on the integration to change:

| Option | Default | Notes |
| --- | --- | --- |
| Model | `lumo-lite` | The list comes from the API. `lumo-max` is more capable, slower and costs more. |
| Instructions | Home Assistant's default | Templates are supported. |
| Control Home Assistant | Assist | Clear it for a chat-only agent. |
| Reasoning effort | None | Higher levels are slower and cost more. |
| Web search | Off | Lets Lumo search the web on its side. |
| Maximum response tokens | Empty | Empty uses the model's own limit. |

Only entities exposed to Assist are visible to Lumo. Their names, areas and states are sent to Proton with each request.

Lumo and the Lumo logo are trademarks of Proton. This project is not affiliated with or endorsed by Proton.

## Development

```sh
pip install -r requirements_test.txt
pytest
```
