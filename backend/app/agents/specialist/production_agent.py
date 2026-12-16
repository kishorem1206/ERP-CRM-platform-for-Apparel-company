"""Production specialist — lot tracking and WIP queries via OpenAI-compatible tool calling."""
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.tools.db_tools import ACCESS_NOTE, limit_of, query_production_lots, run_tool
from app.core.llm import run_agent_loop

SYSTEM = """You are the Production Specialist for an Apparel Manufacturing ERP.

You help with:
- Production lot status and progress tracking
- WIP (Work In Progress) monitoring
- Delivery timeline checking
- Stage-wise completion (cutting, making, finishing, QC, packing)

Use the provided tools. Never guess lot numbers, quantities, or delivery dates.
"""

TOOLS = [
    {
        "name": "get_production_lots",
        "description": "Get production lot list. Filter by status. Lots in progress are cutting, checking or packing. Status values: cutting, checking, packing, completed, cancelled.",
        "input_schema": {
            "type": "object",
            "properties": {
                "status": {
                    "type": "string",
                    "description": "Status filter: cutting, checking, packing, completed, cancelled"
                },
                "limit": {
                    "type": "integer",
                    "description": "Number of records to return (default 10)"
                }
            }
        },
    },
]


async def run_production_agent(
    message: str,
    history: list[dict],
    db: AsyncSession,
    company_id: str,
    permissions: list[str],
) -> str:
    async def exec_tool(name: str, args: dict) -> str:
        if name == "get_production_lots":
            return await run_tool(db, permissions, name,
                                  lambda: query_production_lots(db, company_id, status=args.get("status"), limit=limit_of(args)),
                                  "No production lots found.")
        return await run_tool(db, permissions, name, None, "")

    return await run_agent_loop(
        system=SYSTEM + "\n" + ACCESS_NOTE, tools=TOOLS, history=history,
        message=message, exec_tool=exec_tool,
    )
