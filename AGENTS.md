# XingChenBio ERP

- Backend: `xing_chen_bio_backend/` (Flask + SQLAlchemy + Pydantic)
- Frontend: `frontend/` (Vue 3 + TypeScript + Element Plus; UI design & multi-viewport checklist in `frontend/AGENTS.md`)
- Checks: `cd xing_chen_bio_backend && python3 scripts/check_erp_invariants.py && python3 -m pytest -q && python3 -m formal_verification.run_all`
- Frontend build: `cd frontend && npm run build`
