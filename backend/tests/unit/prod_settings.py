"""A valid production configuration for tests that need APP_ENV=production."""

PRODUCTION_SECRET = "p" * 8 + "q" * 8 + "r" * 8 + "s" * 8 + "0123456789abcdef"

PRODUCTION_ENV = {
    "APP_ENV": "production",
    "SECRET_KEY": PRODUCTION_SECRET,
    "FRONTEND_URL": "https://recapz.test",
    "ALLOW_FAKE_PROVIDERS": "true",
}

PRODUCTION_KWARGS = {
    "app_env": "production",
    "secret_key": PRODUCTION_SECRET,
    "frontend_url": "https://recapz.test",
    "allow_fake_providers": True,
}
