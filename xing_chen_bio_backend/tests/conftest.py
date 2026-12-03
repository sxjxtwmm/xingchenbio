"""Pytest fixtures: Flask test app, isolated in-memory SQLite DB, and JWT auth headers."""

from __future__ import annotations

import pytest

from app import create_app
from app.extensions import db


@pytest.fixture()
def app():
    application = create_app("testing")
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def auth_headers(client):
    """Bootstrap a tenant company + super-admin user and return Bearer auth headers."""
    resp = client.post(
        "/api/v1/auth/bootstrap",
        json={
            "company_code": "XC001",
            "company_name": "星尘生物",
            "username": "admin",
            "password": "Password123!",
            "employee_name": "张经理",
        },
    )
    assert resp.status_code == 201

    login_resp = client.post(
        "/api/v1/auth/login",
        json={
            "company_code": "XC001",
            "username": "admin",
            "password": "Password123!",
        },
    )
    assert login_resp.status_code == 200
    token = login_resp.get_json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}
