"""Pytest fixtures: Flask test app, isolated in-memory SQLite DB, and JWT auth headers."""

from __future__ import annotations

import pytest

from app import create_app
from app.core.constants import DataScope
from app.extensions import db
from app.models.auth import UserAccount
from app.models.org import Employee
from app.services.auth_service import AuthService


@pytest.fixture()
def app():
    application = create_app("testing")
    with application.app_context():
        db.create_all()
        AuthService.ensure_builtin_permissions(commit=True)
        AuthService.seed_preset_roles(commit=True)

        employee = Employee(name="张经理", status=1)
        db.session.add(employee)
        db.session.flush()

        admin = UserAccount(
            username="admin",
            employee_id=employee.id,
            is_super_admin=1,
            data_scope=DataScope.COMPANY.value,
            status=1,
            token_version=1,
        )
        admin.set_password("Password123!")
        db.session.add(admin)
        db.session.commit()

        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def auth_headers(client):
    """Log in the seeded single-tenant administrator and return Bearer headers."""
    login_resp = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "Password123!"},
    )
    assert login_resp.status_code == 200
    token = login_resp.get_json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}
