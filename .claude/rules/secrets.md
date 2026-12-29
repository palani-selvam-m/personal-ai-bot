# Secrets

- Never read, print, search, copy or edit `.env` or any other file holding real keys or tokens, including `backend/data/`.
- Do not run commands or code that would display their values (for example printing `Settings()` or environment variables).
- `.env.example` is safe to read and edit. To add a setting, add its name there and ask the user to put the value in `.env`.
- To check whether a key works, rely on the app's responses and error messages, never on the value.
