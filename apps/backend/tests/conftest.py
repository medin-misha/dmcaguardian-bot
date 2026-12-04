"""Only synthetic credentials and unresolvable endpoints for unit tests."""
import os

os.environ.update(debug="false", database_url="postgresql+asyncpg://unit:unit@invalid.invalid/unit",
                  jwt_secret_key="synthetic-unit-jwt-secret-not-for-production", service_token="synthetic-unit-service-not-for-production",
                  s3_access_key="unit-test-key", s3_secret_key="synthetic-unit-storage-secret", s3_bucket="fixture",
                  s3_endpoint="invalid.invalid:8333", rabbitmq_enabled="false", user_bot="123:test")
