# Admin page

Open `http://<host>:29407`.

## First run

Enter the setup code printed in the service log and choose a password of 12 to 200 characters. Forgotten password: `run.bat reset`, which clears it and prints a new code.

The password is kept only while the page is open: after a reload, log in again.

## Library

- **New collection** (plus button): it belongs to `admin`. Mark it shared for agents to search it.
- **Add documents**: files or typed text. Each one is read, split into passages and embedded. Uploads go on while you use another page, but a reload or signing out stops them.
- The buttons beside the name share the collection or make it private, **reindex** it and delete it. Reindexing embeds every passage again with the current model; a failed reindex keeps the old index.

You see and manage every collection, including other owners'.

## Search

Shows what agents get, with score, source and any warning.

## Models

One card per job, with its state. The pencil button changes it.

| Job | Modes |
|---|---|
| Embedding | built-in, LocalRouter or compatible, OpenAI |
| Reranking | built-in, LocalRouter or compatible, off |
| OCR | built-in, LocalRouter or compatible, OpenAI, Anthropic, off |

**OpenAI** (embedding, OCR) and **Anthropic** (OCR) need a key and a model name; a blank address means their own. Changing a job's API clears its saved key.

**LocalRouter or compatible** takes a base address such as `http://host.docker.internal:<port>`, an optional token and, for embedding and reranking, an optional model name. A saved token is never shown again.

**Save before downloading.** A built-in model is downloaded only with its Download button. After changing the embedding model, reindex your collections.

## Settings

Maximum file size is 1 to 100 MB. Maximum passages per collection is 1,000 to 5,000,000 (default 100,000); search takes about 1 second per 100,000 passages searched. Lowering it deletes nothing; only new documents over the limit are refused.

The admin password and the theme are changed here too.

## Tokens

A token is shown once. **Allow delegation** lets it act for named users; use it only for a trusted program such as Armory.

## Problems

| You see | Do this |
|---|---|
| "weights are missing" | Press Download for that job on the Models page |
| "searched by keyword only" | Reindex the collection |
| "Embedding the query failed" | Check the embedding server, or the model download |
| Images are rejected | Turn OCR on |
| A scanned PDF has no text | Turn OCR on |
