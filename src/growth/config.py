from functools import lru_cache
from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="GROWTH_", env_file=".env", extra="ignore", hide_input_in_errors=True
    )
    database_url: str = "sqlite:///./growth.db"
    vendor_database_url: str = "sqlite:///./vendor.db"
    execution: str = "inline"
    temporal_address: str = "localhost:7233"
    temporal_namespace: str = "default"
    kafka_servers: str = "localhost:9092"
    kafka_security_protocol: Literal["PLAINTEXT", "SSL", "SASL_SSL"] = "PLAINTEXT"
    kafka_sasl_mechanism: Literal["PLAIN", "SCRAM-SHA-512", "OAUTHBEARER"] = "SCRAM-SHA-512"
    kafka_username: str = ""
    kafka_password: SecretStr = SecretStr("")
    kafka_ca_file: str = ""
    temporal_tls: bool = False
    temporal_api_key: SecretStr = SecretStr("")
    temporal_ca_file: str = ""
    temporal_cert_file: str = ""
    temporal_key_file: str = ""
    temporal_server_name: str = ""

    auth_secret: str = ""
    oidc_issuer: str = ""
    oidc_audience: str = "growth-api"
    oidc_jwks_url: str = ""
    otel_enabled: bool = False
    otel_endpoint: str = ""
    region: Literal["us-east-1", "eu-west-1", "ap-southeast-2"] = "us-east-1"
    runtime_mode: Literal["development", "enterprise"] = "development"
    model_provider: Literal["deterministic", "openai_compatible", "azure_foundry"] = "deterministic"
    model_base_url: str = ""
    model_name: str = ""
    model_region: str = ""
    model_api_key: SecretStr = SecretStr("")
    model_allowed_hosts: list[str] = []
    # Approved model profiles tenants may choose from (ADR-013), JSON list with credentials;
    # never logged or returned by the API.
    model_profiles: SecretStr = SecretStr("[]")
    # Microsoft Foundry: model_base_url is the resource endpoint, model_name the deployment
    # and model_region the Azure region, which must be bound to the runtime region.
    foundry_auth: Literal["api_key", "entra"] = "api_key"
    foundry_api_version: str = "2024-05-01-preview"
    foundry_entra_tenant_id: str = ""
    foundry_entra_client_id: str = ""
    foundry_entra_client_secret: SecretStr = SecretStr("")
    # Read-only advertising reporting credentials per tenant (JSON); never logged.
    ad_reporting_profiles: SecretStr = SecretStr("{}")
    worker_concurrency: int = 16
    source_bindings: str = (
        '{"console-enterprise-demo":{"tenantId":"tenant-demo","region":"us-east-1"}}'
    )
    sandbox_url: str = ""
    sandbox_allowed_hosts: list[str] = []
    allow_internal_sandbox: bool = False
    sandbox_bindings: SecretStr = SecretStr("{}")
    connector_profiles: SecretStr = SecretStr("{}")
    policy_path: str = "workflows/agent-policies.yaml"
    # MCP server for customer-side agents (ADR-016). stdio reads its bearer token from
    # GROWTH_MCP_TOKEN; Streamable HTTP takes the token from each request.
    mcp_token: SecretStr = SecretStr("")
    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8100
    # The resource URL this server is known by (RFC 9728 / RFC 8707). Required for HTTP.
    mcp_resource_url: str = ""
    # Expected token audience. Empty means the API's audience; deployments should set a
    # distinct value so API tokens are not accepted by the MCP server.
    mcp_audience: str = ""
    mcp_rate_limit_per_minute: int = 60

    @model_validator(mode="after")
    def secure_runtime(self) -> "Settings":
        if not 1 <= self.worker_concurrency <= 256:
            raise ValueError("WORKER_CONCURRENCY_INVALID")
        if not 1 <= self.mcp_rate_limit_per_minute <= 10_000:
            raise ValueError("MCP_RATE_LIMIT_INVALID")
        if self.model_provider == "openai_compatible" and (
            not self.model_api_key.get_secret_value()
            or not self.model_name
            or self.model_region != self.region
        ):
            raise ValueError("MODEL_CONFIGURATION_REQUIRED")
        if self.model_provider == "azure_foundry":
            from growth.enterprise.foundry import REGION_BINDING

            credential = (
                self.model_api_key.get_secret_value()
                if self.foundry_auth == "api_key"
                else self.foundry_entra_client_secret.get_secret_value()
                and self.foundry_entra_tenant_id
                and self.foundry_entra_client_id
            )
            if (
                not credential
                or not self.model_name
                or self.model_region not in REGION_BINDING.get(self.region, set())
            ):
                raise ValueError("MODEL_CONFIGURATION_REQUIRED")
        if self.runtime_mode == "enterprise" and self.allow_internal_sandbox:
            raise ValueError("ENTERPRISE_REQUIRES_HTTPS_SANDBOX")
        if self.runtime_mode == "enterprise" and (
            not self.oidc_issuer.startswith("https://")
            or not self.database_url.startswith("postgresql")
            or self.execution != "temporal"
            or self.kafka_security_protocol == "PLAINTEXT"
            or not self.temporal_tls
            or not (
                self.temporal_api_key.get_secret_value()
                or (self.temporal_cert_file and self.temporal_key_file)
            )
            or "sslmode=verify-full" not in self.database_url
            or "sslmode=verify-full" not in self.vendor_database_url
        ):
            raise ValueError("ENTERPRISE_REQUIRES_OIDC_POSTGRES_TEMPORAL")
        return self


@lru_cache
def settings() -> Settings:
    return Settings()
