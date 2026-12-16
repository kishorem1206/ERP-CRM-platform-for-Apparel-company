"""Sales specialist — order and invoice queries via OpenAI-compatible tool calling."""
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.tools.db_tools import ACCESS_NOTE, limit_of, query_outstanding_invoices, query_sales_orders, run_tool
from app.core.llm import run_agent_loop

SYSTEM = """You are the Sales Specialist for an Apparel Manufacturing ERP.

You help with:
- Sales order status and tracking
- Customer outstanding invoices and payment status
- Delivery schedules and delays
- Customer-wise sales summaries

Use the provided tools to fetch real data. Never invent order numbers, amounts, or customer names.
"""

TOOLS = [
    {
        "name": "get_sales_orders",
        "description": "Get recent sales orders. Filter by status (draft, confirmed, processing, partial = part delivered, completed, cancelled) or customer name. Open orders are confirmed, processing or partial.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "description": "Order status filter: draft, confirmed, processing, partial, completed, cancelled"
                },
                "customer_name": {
                    "type": "string",
                    "description": "Partial customer name to filter"
                },
                "limit": {
                    "type": "integer",
                    "description": "Number of records (default 10)"
                }
            }
        },
    },
    {
        "name": "get_outstanding_invoices",
        "description": "Get unpaid or partially paid invoices. Use for 'what is outstanding', 'overdue invoices', 'customer receivables'.",
        "input_schema": {
            "type": "object",
            "properties": {
                "customer_name": {
                    "type": "string",
                    "description": "Partial customer name to filter"
                }
            }
        },
    },
]


async def run_sales_agent(
    message: str,
    history: list[dict],
    db: AsyncSession,
    company_id: str,
    permissions: list[str],
) -> str:
    async def exec_tool(name: str, args: dict) -> str:
        if name == "get_sales_orders":
            return await run_tool(db, permissions, name,
                                  lambda: query_sales_orders(db, company_id, status=args.get("status"),
                                                             customer_name=args.get("customer_name"), limit=limit_of(args)),
                                  "No sales orders found.")
        if name == "get_outstanding_invoices":
            return await run_tool(db, permissions, name,
                                  lambda: query_outstanding_invoices(db, company_id, args.get("customer_name")),
                                  "No invoices have anything outstanding.")
        return await run_tool(db, permissions, name, None, "")

    return await run_agent_loop(
        system=SYSTEM + "\n" + ACCESS_NOTE, tools=TOOLS, history=history,
        message=message, exec_tool=exec_tool,
    )
