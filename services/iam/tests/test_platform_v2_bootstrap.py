from app.scripts import bootstrap_platform_admin


def test_bootstrap_skips_existing_without_promote(monkeypatch) -> None:
    class _Settings:
        bootstrap_admin_email = "admin@example.com"
        bootstrap_admin_password = "Secret123"
        bootstrap_allow_promote = False

    monkeypatch.setattr(bootstrap_platform_admin, "settings", _Settings())

    class _User:
        email = "admin@example.com"

    class _Session:
        def scalars(self, _stmt):
            return self

        def first(self):
            return _User()

        def close(self):
            return None

        def commit(self):
            raise AssertionError("existing user must not be promoted")

        def rollback(self):
            return None

    monkeypatch.setattr(bootstrap_platform_admin, "SessionLocal", lambda: _Session())
    bootstrap_platform_admin.main()
