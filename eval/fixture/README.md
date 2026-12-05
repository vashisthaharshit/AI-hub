# shopkit

A small shop: Python backend (`shopkit/`) and a plain JavaScript frontend (`web/`).

- Backend tests: `python -m unittest discover -s tests`
- Frontend tests: `cd web && node --test`
- CLI: `python -m shopkit.cli --db shop.json seed`, then `products`, `search TEXT`, `order USER PID:QTY`

Money is stored as integer paise (`price_cents`). The API is `shopkit.api.Api(store).handle(method, path, body)`
and returns `(status, dict)`.
