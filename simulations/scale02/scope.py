"""Establish a disposable fixture-only runtime before importing host services."""

import os

# Never inherit a user's operational database, JWT secret or resource installation.
os.environ.update(
    ENVIRONMENT="development",
    DATABASE_URL="postgresql://omnipath:omnipath@localhost:5432/omnipath",
    JWT_SECRET_KEY="scale02-disposable-fixture-key-not-for-deployment",
    ILE_RESOURCE_ROOT="",
    NATS_ENABLED="false",
    OTEL_ENABLED="false",
    LANGCHAIN_TRACING_V2="false",
    LANGSMITH_TRACING="false",
)
