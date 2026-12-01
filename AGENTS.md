# Architecture rules

- Keep HTTP validation in the API/Pydantic layer, decisions in services, and SQL in repositories; this separates transport, business behavior and persistence.
- Start every document as pending_review and record explicit human decisions atomically with their history; automated processing must never approve a document.
- Configure resources at application startup and inject sessions per request; imports must not create data directories or databases.
- This package runs on local Python with FastAPI, not the Lovable web runtime; it is an independent source delivery.
