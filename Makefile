.PHONY: check migrate api
check:
	python scripts/check.py
migrate:
	alembic upgrade head
api:
	uvicorn core.api.app:create_app --factory --reload
