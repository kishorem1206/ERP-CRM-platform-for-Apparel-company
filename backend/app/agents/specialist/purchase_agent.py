"""Purchase specialist — PO status and vendor payment queries."""
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.tools.db_tools import ACCESS_NOTE, limit_of, query_purchase_orders, query_vendor_outstanding, run_tool
from app.core.llm import run_agent_loop

SYSTEM = """You are the Purchase Specialist for an Apparel Manufacturing ERP.

You help with:
- Purchase order status (open, approved, received, closed)
- Goods receipt tracking (GRNs)
- Vendor payment and outstanding payables
- Pending deliveries from vendors

Use tools to get real data. Never guess PO numbers or amounts.
"""

TOOLS = [
    {
        "name": "get_purchase_orders",
        "description": "Get recent purchase orders. Filter by status: draft, approved, partial (part received), received, close_requested, closed, cancelled. Pending POs are approved or partial.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "description": "Status filter: draft, approved, partial, received, close_requested, closed, cancelled"
                },
                "limit": {
                    "type": "integer",
                    "description": "Number of records (default 10)"
                }
            }
        },
    },
    {
        "name": "get_vendor_outstanding",
        "description": "Get outstanding amounts payable to vendors.",
        "input_schema": {
            "type": "object",
            "properties": {}
        },
    },
]


async def run_purchase_agent(
    message: str,
    history: list[dict],
    db: AsyncSession,
    company_id: str,
    permissions: list[str],
) -> str:
    async def exec_tool(name: str, args: dict) -> str:
        if name == "get_purchase_orders":
            return await run_tool(db, permissions, name,
                                  lambda: query_purchase_orders(db, company_id, status=args.get("status"), limit=limit_of(args)),
                                  "No purchase orders found.")
        if name == "get_vendor_outstanding":
            return await run_tool(db, permissions, name,
                                  lambda: query_vendor_outstanding(db, company_id), "Nothing is owed to vendors.")
        return await run_tool(db, permissions, name, None, "")

    return await run_agent_loop(
        system=SYSTEM + "\n" + ACCESS_NOTE, tools=TOOLS, history=history,
        message=message, exec_tool=exec_tool,
    )
