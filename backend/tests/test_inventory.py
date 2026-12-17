"""Inventory API tests: client status changes persist across requests."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.enums import RoleName
from app.models.inventory import ClientDevice, ClientSource, ClientStatus
from tests.conftest import Account, AccountFactory, TenantFactory

MAC = "AA:BB:CC:DD:EE:FF"


async def _login(client: AsyncClient, account: Account) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/login",
        json={"username": account.user.username, "password": account.password},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.mark.asyncio(loop_scope="session")
async def test_inventory_status_changes_survive_request_sessions(
    client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    tenant_factory: TenantFactory,
    account_factory: AccountFactory,
) -> None:
    tenant = await tenant_factory()
    admin = await account_factory(tenant, role=RoleName.ADMIN)
    headers = await _login(client, admin)

    async with session_factory() as session:
        session.add(
            ClientDevice(
                tenant_id=tenant.id,
                device_id=None,
                mac_address=MAC,
                ip_address="192.0.2.50",
                hostname="laptop-01",
                source=ClientSource.ARP,
                status=ClientStatus.ACTIVE,
            )
        )
        await session.commit()

    # Every API request uses a fresh session. Without a commit in the
    # endpoint, the following GET would still see the old status.
    blocked = await client.post(
        f"/api/v1/inventory/clients/{MAC}/block",
        headers=headers,
        json={"mac_address": MAC, "reason": "untrusted"},
    )
    assert blocked.status_code == 200, blocked.text
    after_block = await client.get(f"/api/v1/inventory/clients/{MAC}", headers=headers)
    assert after_block.status_code == 200, after_block.text
    assert after_block.json()["status"] == "blocked"

    paused = await client.post(
        f"/api/v1/inventory/clients/{MAC}/pause",
        headers=headers,
        json={"mac_address": MAC, "minutes": 15, "reason": "maintenance"},
    )
    assert paused.status_code == 200, paused.text
    after_pause = await client.get(f"/api/v1/inventory/clients/{MAC}", headers=headers)
    assert after_pause.status_code == 200, after_pause.text
    assert after_pause.json()["status"] == "paused"
    assert after_pause.json()["paused_until"] is not None

    unblocked = await client.post(
        f"/api/v1/inventory/clients/{MAC}/unblock",
        headers=headers,
    )
    assert unblocked.status_code == 200, unblocked.text
    after_unblock = await client.get(f"/api/v1/inventory/clients/{MAC}", headers=headers)
    assert after_unblock.status_code == 200, after_unblock.text
    assert after_unblock.json()["status"] == "active"
    assert after_unblock.json()["paused_until"] is None
