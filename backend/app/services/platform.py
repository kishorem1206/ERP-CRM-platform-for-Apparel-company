"""Platform Owner actions: list, create, view, edit, suspend and reactivate
companies. Only company metadata and users are read here; never business
records. Every change is written to platform_audit_log."""
from __future__ import annotations

import secrets
import string
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import case, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.utils.search import like_contains
from app.core.security import hash_password, normalize_email
from app.models.company import Company
from app.models.platform import PlatformAuditLog
from app.models.user import Permission, RefreshToken, Role, RolePermission, User, UserRole
from app.services.company_defaults import initialize_company
from app.services.identity import COMPANY_ACTIVE, COMPANY_SUSPENDED

EDITABLE = ("name", "gstin", "pan", "address", "city", "state", "pincode", "phone", "email", "website")


class PlatformError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message


def temporary_password() -> str:
    """12 characters, easy to read out (no 0/O/1/l/I), always with a digit."""
    alphabet = "".join(c for c in string.ascii_letters + string.digits if c not in "0O1lI")
    while True:
        pwd = "".join(secrets.choice(alphabet) for _ in range(12))
        if any(c.isdigit() for c in pwd) and any(c.isupper() for c in pwd) and any(c.islower() for c in pwd):
            return pwd


def _state_code(gstin: str | None) -> int | None:
    g = (gstin or "").strip()
    return int(g[:2]) if len(g) >= 2 and g[:2].isdigit() else None


def _clean(v):
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


async def audit(db: AsyncSession, admin_id, action: str, company_id=None, **detail) -> None:
    db.add(PlatformAuditLog(admin_id=admin_id, action=action, company_id=company_id, detail=detail or None))


class PlatformService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_companies(self, search: str | None = None, status: str | None = None) -> list[dict]:
        users = (
            select(
                User.company_id.label("cid"),
                func.count().label("total"),
                func.count().filter(User.is_active.is_(True)).label("active"),
                func.max(User.last_login_at).label("last_login"),
            ).group_by(User.company_id).subquery()
        )
        owner = (
            select(User.company_id.label("cid"), func.min(User.email).label("admin_email"))
            .where(User.is_owner.is_(True)).group_by(User.company_id).subquery()
        )
        q = (
            select(Company, users.c.total, users.c.active, users.c.last_login, owner.c.admin_email)
            .outerjoin(users, users.c.cid == Company.id)
            .outerjoin(owner, owner.c.cid == Company.id)
        )
        if search and search.strip():
            like = like_contains(search.strip())   # % and _ taken literally
            q = q.where(or_(*(col.ilike(like, escape="\\") for col in (
                Company.name, Company.city, owner.c.admin_email, Company.gstin))))
        if status:
            q = q.where(Company.status == status)
        # Companies with users first, newest first; empty ones last.
        q = q.order_by(case((func.coalesce(users.c.total, 0) == 0, 1), else_=0), Company.created_at.desc())
        rows = (await self.db.execute(q)).all()
        return [{
            "id": str(c.id), "name": c.name, "status": c.status, "city": c.city, "state": c.state,
            "gstin": c.gstin, "users_total": total or 0, "users_active": active or 0,
            "admin_email": admin_email, "last_login_at": last_login.isoformat() if last_login else None,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "suspended_at": c.suspended_at.isoformat() if c.suspended_at else None,
        } for c, total, active, last_login, admin_email in rows]

    async def get_company(self, company_id: UUID) -> dict:
        c = await self._company(company_id)
        roles = (
            select(UserRole.user_id, func.array_agg(Role.name).label("roles"))
            .join(Role, Role.id == UserRole.role_id).group_by(UserRole.user_id).subquery()
        )
        users = (await self.db.execute(
            select(User, roles.c.roles).outerjoin(roles, roles.c.user_id == User.id)
            .where(User.company_id == company_id)
            .order_by(User.is_owner.desc(), User.created_at)
        )).all()
        return {
            **{k: getattr(c, k) for k in EDITABLE},
            "id": str(c.id), "status": c.status, "state_code": c.state_code,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "suspended_at": c.suspended_at.isoformat() if c.suspended_at else None,
            "users": [{
                "id": str(u.id), "email": u.email, "full_name": u.full_name, "is_active": u.is_active,
                "is_owner": u.is_owner, "must_change_password": u.must_change_password,
                "totp_enabled": bool(u.totp_enabled),
                "locked": bool(u.locked_until and u.locked_until > datetime.now(timezone.utc)),
                "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
                "roles": sorted(r or []),
            } for u, r in users],
        }

    async def create_company(self, data: dict, admin_email: str, admin_name: str | None, by_admin) -> tuple[dict, str]:
        """The company, an Administrator role with every permission and its first
        admin user, in one transaction. Returns (company, temporary password)."""
        name = _clean(data.get("name"))
        if not name:
            raise PlatformError(422, "VALIDATION", "Company name is required")
        email = normalize_email(admin_email)
        await self._gstin_free(data.get("gstin"))
        if (await self.db.execute(select(User.id).where(func.lower(User.email) == email))).first():
            raise PlatformError(409, "EMAIL_IN_USE", "That admin email is already used by another login")

        now = datetime.now(timezone.utc)
        fields = {k: _clean(data.get(k)) for k in EDITABLE}
        fields["name"] = name
        company = Company(
            **fields, state_code=_state_code(fields.get("gstin")), currency="INR",
            status=COMPANY_ACTIVE, created_by_platform_admin_id=by_admin, created_at=now, updated_at=now,
        )
        self.db.add(company)
        await self.db.flush()

        role = Role(company_id=company.id, name="Administrator", is_system=True)
        self.db.add(role)
        await self.db.flush()
        for (perm_id,) in (await self.db.execute(select(Permission.id))).all():
            self.db.add(RolePermission(role_id=role.id, permission_id=perm_id))

        password = temporary_password()
        admin = User(
            company_id=company.id, email=email, hashed_password=hash_password(password),
            full_name=_clean(admin_name), is_active=True, is_owner=True, must_change_password=True,
        )
        self.db.add(admin)
        await self.db.flush()
        self.db.add(UserRole(user_id=admin.id, role_id=role.id))
        await self.db.flush()
        # Starter setup (units, stores, processes, numbering, CRM, retail…), in
        # the same transaction: if any of it fails, nothing is created.
        added = await initialize_company(self.db, company.id)
        await audit(self.db, by_admin, "company.created", company.id, name=name, admin_email=email,
                    starter_setup=added)
        await self.db.flush()
        return await self.get_company(company.id), password

    async def apply_starter_setup(self, company_id: UUID, by_admin) -> dict[str, int]:
        """Add whatever starter setup the company is missing (nothing is changed
        or removed). Returns the rows added per item."""
        await self._company(company_id)
        added = await initialize_company(self.db, company_id)
        await audit(self.db, by_admin, "company.starter_setup", company_id,
                    added={k: v for k, v in added.items() if v})
        return added

    async def _gstin_free(self, gstin: str | None, except_id: UUID | None = None) -> None:
        """One company per GSTIN."""
        g = _clean(gstin)
        if not g:
            return
        q = select(Company.name).where(func.upper(Company.gstin) == g.upper())
        if except_id:
            q = q.where(Company.id != except_id)
        other = (await self.db.execute(q)).scalars().first()
        if other:
            raise PlatformError(409, "GSTIN_IN_USE", f"Another company ({other}) already has GSTIN {g}")

    async def update_company(self, company_id: UUID, data: dict, by_admin) -> dict:
        c = await self._company(company_id)
        if "gstin" in data:
            await self._gstin_free(data["gstin"], company_id)
        changed = {}
        for k in EDITABLE:
            if k in data:
                v = _clean(data[k])
                if k == "name" and not v:
                    raise PlatformError(422, "VALIDATION", "Company name is required")
                if getattr(c, k) != v:
                    changed[k] = v
                    setattr(c, k, v)
        if "gstin" in changed:
            c.state_code = _state_code(c.gstin) or c.state_code
        if changed:
            c.updated_at = datetime.now(timezone.utc)
            await audit(self.db, by_admin, "company.updated", c.id, fields=sorted(changed))
        await self.db.flush()
        return await self.get_company(company_id)

    async def _company_user(self, company_id: UUID, user_id: UUID) -> User:
        await self._company(company_id)
        u = (await self.db.execute(
            select(User).where(User.id == user_id, User.company_id == company_id))).scalar_one_or_none()
        if not u:
            raise PlatformError(404, "NOT_FOUND", "User not found in this company")
        return u

    async def issue_temporary_password(self, company_id: UUID, user_id: UUID, by_admin) -> str:
        """A new temporary password for a user who can't sign in: they must change it at
        sign-in, any lock is cleared and every session of theirs ends. Returned once."""
        u = await self._company_user(company_id, user_id)
        password = temporary_password()
        now = datetime.now(timezone.utc)
        u.hashed_password = hash_password(password)
        u.must_change_password = True
        u.failed_login_count = 0
        u.locked_until = None
        u.updated_at = now
        await self.db.execute(update(RefreshToken).where(RefreshToken.user_id == u.id, RefreshToken.revoked_at.is_(None))
                              .values(revoked_at=now))
        await audit(self.db, by_admin, "user.temporary_password", company_id, user_id=str(u.id), email=u.email)
        await self.db.flush()
        return password

    async def turn_off_2fa(self, company_id: UUID, user_id: UUID, by_admin) -> dict:
        """For a user who lost their authenticator: 2FA off, so they can sign in and set it up again."""
        u = await self._company_user(company_id, user_id)
        if u.totp_enabled or u.totp_secret:
            u.totp_enabled = False
            u.totp_secret = None
            u.updated_at = datetime.now(timezone.utc)
            await audit(self.db, by_admin, "user.2fa_turned_off", company_id, user_id=str(u.id), email=u.email)
        await self.db.flush()
        return await self.get_company(company_id)

    async def set_status(self, company_id: UUID, status: str, by_admin) -> dict:
        c = await self._company(company_id)
        if c.status != status:
            now = datetime.now(timezone.utc)
            c.status = status
            c.suspended_at = now if status == COMPANY_SUSPENDED else None
            c.updated_at = now
            if status == COMPANY_SUSPENDED:
                # Every user of the company is signed out everywhere.
                await self.db.execute(
                    update(RefreshToken)
                    .where(RefreshToken.user_id.in_(select(User.id).where(User.company_id == company_id)),
                           RefreshToken.revoked_at.is_(None))
                    .values(revoked_at=now)
                )
            await audit(self.db, by_admin, "company.suspended" if status == COMPANY_SUSPENDED else "company.activated", c.id)
        await self.db.flush()
        return await self.get_company(company_id)

    async def _company(self, company_id: UUID) -> Company:
        c = (await self.db.execute(select(Company).where(Company.id == company_id))).scalar_one_or_none()
        if c is None:
            raise PlatformError(404, "NOT_FOUND", "Company not found")
        return c
