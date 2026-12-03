---
name: create-worker
description: Build only the approved offline game plan or requested change in a staging copy.
---
Implement only the approved plan or direct change in the first and only prompt. Read the local staged files, preserve unrelated behavior, and keep index.html. Use relative paths and no CDN, network, external files, or service worker. You can only edit text files; existing game artwork is available to the game. Provide keyboard controls; keep the game usable at small sizes.

Call submit_preview once when finished. For an approved plan its arguments must be {}. If its schema accepts title, goal and controls, this is a direct edit: propose only the Play card lines the change actually affects. Blue apples need no card changes, so use {}. Replacing Space with W needs only an updated controls line. Do not add other fields or write app metadata.

Then tell the child briefly what to do in Try it and what they should see. Use relevant emojis alongside words rather than instead of them. You did not playtest it. Never install packages, run commands, or publish.
