# Screenshot capture notes

Captured on October 2, 2026 for the root README, using the existing local application and database.

- `overview.jpg`: full-page screenshot of the document library before opening a detail.
- `document-detail.jpg`: browser-cropped screenshot of the expanded original text for existing document ID 4.
- Captured through the Codex in-app browser at its default viewport. No DOM or CSS changes, synthesized UI, response mocks, image retouching, or added database records were used.
- Existing records ID 3 (metadata only) and ID 4 (imported UTF-8 note) were reused. They are not seeded by a fresh checkout.
- Docker Desktop, the existing PostgreSQL service, FastAPI, and Vite were started for the capture. The API health and the document list/detail were visibly working. This was a documentation capture, not a new outage experiment or a rerun of the automated suite.

To reproduce: follow the root README setup, import your own short technical note through `/docs`, open the frontend, and capture the library. Select the note's View original action and capture the text region. Do not expose private notes or credentials in public screenshots.
