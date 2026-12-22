from fastapi import APIRouter, Depends

from app.api.v1.endpoints import bulk_documents, retail_orders, cron, documents, admin, attachments, auth, health, agents, crm, notifications, products, master, purchase, sales, production, finance, inventory, reports, materials, whatsapp, retail, style_images, dyeing, fabric, lot_allocations, platform

from app.api.v1.tenant_guard import tenant_guard

# Every route checks that the record ids it is given (path, query, JSON body)
# belong to the signed-in user's company; see tenant_guard.py.
api_router = APIRouter(dependencies=[Depends(tenant_guard)])

api_router.include_router(health.router, tags=["health"])
# Also under /api/v1 so a host that only exposes the web server (which proxies
# /api/*) can health-check the API through it — Render does.
api_router.include_router(health.router, prefix="/api/v1", tags=["health"])
api_router.include_router(auth.router, prefix="/api/v1", tags=["auth"])
api_router.include_router(agents.router, prefix="/api/v1", tags=["agents"])
api_router.include_router(attachments.router, prefix="/api/v1", tags=["attachments"])
api_router.include_router(products.router, prefix="/api/v1", tags=["products"])
api_router.include_router(master.router, prefix="/api/v1", tags=["master"])
api_router.include_router(purchase.router, prefix="/api/v1", tags=["purchase"])
api_router.include_router(sales.router, prefix="/api/v1", tags=["sales"])
api_router.include_router(production.router, prefix="/api/v1", tags=["production"])
api_router.include_router(style_images.router, prefix="/api/v1", tags=["production"])
api_router.include_router(finance.router, prefix="/api/v1", tags=["finance"])
api_router.include_router(inventory.router, prefix="/api/v1", tags=["inventory"])
api_router.include_router(dyeing.router, prefix="/api/v1", tags=["inventory"])
api_router.include_router(fabric.router, prefix="/api/v1", tags=["inventory"])
api_router.include_router(fabric.production_router, prefix="/api/v1", tags=["production"])
api_router.include_router(lot_allocations.router, prefix="/api/v1", tags=["production"])
api_router.include_router(reports.router, prefix="/api/v1", tags=["reports"])
api_router.include_router(admin.router, prefix="/api/v1", tags=["admin"])
api_router.include_router(materials.router, prefix="/api/v1", tags=["materials"])
api_router.include_router(crm.router, prefix="/api/v1", tags=["crm"])
api_router.include_router(notifications.router, prefix="/api/v1", tags=["notifications"])
api_router.include_router(whatsapp.router, prefix="/api/v1", tags=["whatsapp"])
api_router.include_router(bulk_documents.router, prefix="/api/v1", tags=["documents"])
api_router.include_router(documents.router, prefix="/api/v1", tags=["documents"])
api_router.include_router(retail.router, prefix="/api/v1", tags=["retail"])
api_router.include_router(retail_orders.router, prefix="/api/v1", tags=["retail"])
api_router.include_router(cron.router, prefix="/api/v1", tags=["internal"])
# Platform Owner area: its own login and token type, never a company token.
api_router.include_router(platform.router, prefix="/api/v1", tags=["platform"])
