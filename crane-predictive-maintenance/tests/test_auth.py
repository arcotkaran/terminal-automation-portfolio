import secrets

import pytest

from crane_maintenance import auth

PASSWORD = secrets.token_urlsafe(12)


@pytest.fixture
def admin(db):
    auth.create_user("boss", PASSWORD, "admin")
    return "boss"


def test_admin_can_log_in(admin):
    assert auth.verify_admin(admin, PASSWORD)


def test_wrong_password_and_unknown_user_are_refused(admin):
    assert not auth.verify_admin(admin, PASSWORD + "x")
    assert not auth.verify_admin("nobody", PASSWORD)


def test_viewer_cannot_log_in_as_admin(db):
    auth.create_user("guest", PASSWORD, "viewer")
    assert not auth.verify_admin("guest", PASSWORD)
    assert not auth.is_admin("guest")


def test_password_is_stored_as_a_salted_hash(db):
    auth.create_user("one", PASSWORD, "admin")
    auth.create_user("two", PASSWORD, "admin")
    hashes = {db.get_user(name)["hashed_password"] for name in ("one", "two")}
    assert len(hashes) == 2
    assert not any(PASSWORD in h for h in hashes)


def test_account_locks_after_repeated_failures_and_unlocks(admin, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(auth.time, "monotonic", lambda: clock[0])
    for _ in range(auth.MAX_FAILURES):
        auth.verify_admin(admin, "wrong")
    assert not auth.verify_admin(admin, PASSWORD)  # correct, but locked
    clock[0] += auth.LOCK_SECONDS + 1
    assert auth.verify_admin(admin, PASSWORD)


def test_lock_lasts_the_full_time_after_the_last_failure(admin, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(auth.time, "monotonic", lambda: clock[0])
    for _ in range(auth.MAX_FAILURES):
        clock[0] += 14
        auth.verify_admin(admin, "wrong")
    clock[0] += auth.LOCK_SECONDS - 1
    assert auth.is_locked(admin)
    clock[0] += 1
    assert not auth.is_locked(admin)


def test_sql_in_the_username_does_nothing(admin):
    assert not auth.verify_admin("' OR '1'='1", PASSWORD)


@pytest.mark.parametrize("username, password, role", [
    ("", PASSWORD, "admin"),
    ("new", "short", "admin"),
    ("new", "x" * 73, "admin"),
    ("new", PASSWORD, "owner"),
    ("boss", PASSWORD, "admin"),  # taken
])
def test_invalid_accounts_are_rejected(admin, username, password, role):
    with pytest.raises(ValueError):
        auth.create_user(username, password, role)


def test_overlong_password_is_refused_without_an_error(admin):
    assert not auth.verify_admin(admin, "x" * 100)


def test_deleted_admin_loses_access_but_the_last_one_stays(admin, db):
    auth.create_user("second", PASSWORD, "admin")
    db.delete_users([db.get_user("second")["id"]])
    assert not auth.is_admin("second")
    with pytest.raises(ValueError):
        db.delete_users([db.get_user(admin)["id"]])
    assert auth.is_admin(admin)


def test_demo_admin_password_is_random_or_from_the_environment(db, monkeypatch):
    monkeypatch.delenv("DEMO_ADMIN_PASSWORD", raising=False)
    name, generated = auth.create_demo_admin()
    assert auth.verify_admin(name, generated)

    db.init_db()
    with db.connect() as conn:
        conn.execute("DELETE FROM users")
    monkeypatch.setenv("DEMO_ADMIN_PASSWORD", PASSWORD)
    name, generated = auth.create_demo_admin()
    assert generated is None
    assert auth.verify_admin(name, PASSWORD)
