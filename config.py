"""App identity, demo accounts and platform services. Every secret comes from the environment."""

import os
from dataclasses import dataclass, field

# Addresses are plain literals because build_verify only fires event tests when it can read them.
# Passwords come from the environment (.env, never committed).
DEMO_USERS = [
    {"email": os.getenv("VSLA_ADMIN_EMAIL", "admin@vsla.demo"),
     "password": os.getenv("VSLA_ADMIN_PASSWORD", ""),
     "role": "tenant_admin", "full_name": "Avery Quinn", "tenant": "default-tenant", "demo": True},
    {"email": os.getenv("VSLA_ALICE_EMAIL", "alice@vsla.demo"),
     "password": os.getenv("VSLA_ALICE_PASSWORD", ""),
     "role": "tenant_user", "full_name": "Alice Nguyen", "tenant": "default-tenant", "demo": True},
    {"email": os.getenv("VSLA_BOB_EMAIL", "bob@vsla.demo"),
     "password": os.getenv("VSLA_BOB_PASSWORD", ""),
     "role": "tenant_user", "full_name": "Bob Keller", "tenant": "default-tenant", "demo": True},
    {"email": os.getenv("VSLA_AUDITOR_EMAIL", "auditor@vsla.demo"),
     "password": os.getenv("VSLA_AUDITOR_PASSWORD", ""),
     "role": "viewer", "full_name": "Ari Lindqvist", "tenant": "default-tenant", "demo": True},
]


@dataclass
class AppConfig:
    app_name: str = "SLA Evidence Desk"
    app_emoji: str = "🛰️"
    app_description: str = "Turns vendor outages into reviewed evidence packets for SRE and FinOps teams."
    app_og_image: str = ""
    domain_name: str = field(default_factory=lambda: os.getenv("SUPERO_DOMAIN", "demo"))
    admin_email: str = field(default_factory=lambda: os.getenv("SUPERO_ADMIN_EMAIL", ""))
    admin_password: str = field(default_factory=lambda: os.getenv("SUPERO_PASSWORD", ""))
    project_name: str = field(default_factory=lambda: os.getenv("SUPERO_PROJECT", "vendor-sla-desk"))
    tenants: list = field(default_factory=lambda: [
        {"name": "default-tenant", "display_name": "Reliability Engineering"},
    ])
    users: list = field(
        default_factory=lambda: [user for user in DEMO_USERS if user["password"]])
    # "workflows" must stay last: the engine needs the other services imported first.
    services: list = field(default_factory=lambda: ["approval", "notification", "workflows"])
    public_schemas: list = field(default_factory=list)
