from app.clients.http import SourceClient
from app.core.config import settings

iam_client = SourceClient(settings.iam_base_url, "iam")
erp_client = SourceClient(settings.erp_base_url, "erp")
knowledge_client = SourceClient(settings.knowledge_base_url, "knowledge")
copilot_client = SourceClient(settings.copilot_base_url, "copilot")


async def close_clients() -> None:
    await iam_client.close()
    await erp_client.close()
    await knowledge_client.close()
    await copilot_client.close()
