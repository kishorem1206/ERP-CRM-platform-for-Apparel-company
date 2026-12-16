"""Finance specialist — receivables, payables, and outstanding queries."""
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.tools.db_tools import (
    ACCESS_NOTE, query_outstanding_invoices, query_revenue_summary, query_vendor_outstanding, run_tool,
)
from app.core.llm import run_agent_loop

SYSTEM = """You are the Finance Specialist for an Apparel Manufacturing ERP.

You help with:
- Customer receivables (outstanding invoices, overdue amounts)
- Vendor payables (what we owe suppliers)
- Payment status tracking
- Aging analysis

Use the provided tools to fetch real data. Present amounts in Indian Rupees (₹).
Never guess financial figures.
"""

TOOLS = [
    {
        "name": "get_customer_outstanding",
        "description": "Get unpaid or partially paid customer invoices. Use for 'receivables', 'what customers owe us', 'overdue invoices'.",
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
    {
        "name": "get_vendor_outstanding",
        "description": "Get unpaid vendor bills. Use for 'payables', 'what we owe vendors/suppliers', 'vendor outstanding'.",
        "input_schema": {
            "type": "object",
            "properties": {}
        },
    },
    {
        "name": "get_revenue_summary",
        "description": "Get revenue: invoices before GST less credit notes, cancelled invoices left out (GST and the invoiced total are given beside it). Use for 'how much revenue', 'total sales', 'income', 'earnings'. Can be grouped by month or by customer.",
        "input_schema": {
            "type": "object",
            "properties": {
                "period": {
                    "type": "string",
                    "description": "Grouping: 'month' for month-wise breakdown, 'customer' for customer-wise, or omit for overall total."
                }
            }
        },
    },
]


async def run_finance_agent(
    message: str,
    history: list[dict],
    db: AsyncSession,
    company_id: str,
    permissions: list[str],
) -> str:
    async def exec_tool(name: str, args: dict) -> str:
        if name == "get_customer_outstanding":
            return await run_tool(db, permissions, name,
                                  lambda: query_outstanding_invoices(db, company_id, args.get("customer_name")),
                                  "No invoices have anything outstanding.")
        if name == "get_vendor_outstanding":
            return await run_tool(db, permissions, name,
                                  lambda: query_vendor_outstanding(db, company_id), "Nothing is owed to vendors.")
        if name == "get_revenue_summary":
            return await run_tool(db, permissions, name,
                                  lambda: query_revenue_summary(db, company_id, args.get("period")), "No invoices yet.")
        return await run_tool(db, permissions, name, None, "")

    return await run_agent_loop(
        system=SYSTEM + "\n" + ACCESS_NOTE, tools=TOOLS, history=history,
        message=message, exec_tool=exec_tool,
    )
