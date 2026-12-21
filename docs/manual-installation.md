# Manual installation

After installation continue with [Set up](../README.md#set-up).

## Option 1: Add the repository to the store

**Marketplace on Home Assistant 2026.11 and later:**

1. Go to **Settings > Marketplace > Add from link**.
2. Paste this repository's URL.
3. Find "**Proton Lumo Conversation**" in the Marketplace list.
4. Install.

**HACS on Home Assistant 2026.10 and earlier:**

1. Go to **HACS > 3 dots top right > Custom repositories**.
2. Paste this repository's URL.
3. For "**Type**" select "**Integration**".
4. Find "**Proton Lumo Conversation**" in the store list.
5. Install.

## Option 2: Upload the files

1. Download `lumo_conversation.zip` from the [latest (or any) release](https://github.com/bnxdev/ha-lumo-conversation/releases/latest).
2. Extract and check you have a directory named `lumo_conversation` with files (such as `manifest.json`, `client.py`, ...) at the top level inside.
3. Copy `lumo_conversation` into the `custom_components` folder of your Home Assistant configuration.
4. Restart Home Assistant.
