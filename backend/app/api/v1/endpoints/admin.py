from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from app.api.v1.deps import AuthUser, DBSession
from app.core.security import hash_password, normalize_email
from app.models.company import Company, CompanyBankAccount
from app.models.user import Permission, Role, RolePermission, User, UserRole
from app.services.identity import revoke_all_refresh_tokens
from app.services.platform import temporary_password
from app.schemas.admin import (
    AssignRoleBody,
    BankAccountIn,
    BankAccountOut,
    CompanyOut,
    CompanyUpdate,
    PermissionOut,
    RoleCreate,
    RoleOut,
    RoleUpdate,
    SetPermissionsBody,
    UserCreate,
    UserOut,
    UserUpdate,
)
from app.schemas.base import ApiResponse

router = APIRouter()


# ─── helpers ─────────────────────────────────────────────────────────────────

async def _user_out(db, user: User) -> UserOut:
    result = await db.execute(
        select(Role.id, Role.name)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user.id)
    )
    rows = result.all()
    return UserOut(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        phone=user.phone,
        is_active=user.is_active,
        is_owner=user.is_owner,
        last_login_at=user.last_login_at,
        roles=[r[1] for r in rows],
        role_ids=[r[0] for r in rows],
        must_change_password=bool(user.must_change_password),
        totp_enabled=bool(user.totp_enabled),
        locked=bool(user.locked_until and user.locked_until > datetime.now(timezone.utc)),
    )


# ── Who may manage whom (D-295) ──────────────────────────────────────────────
# Managing users must never be a way to gain more access: a user may give only
# roles whose permissions they hold themselves, and manage (switch off, reset,
# change roles of) only users whose access is within theirs. The Company Admin
# (owner) may do anything; their own roles never change here.

async def _codes_of_user(db, user_id) -> set[str]:
    rows = await db.execute(
        select(Permission.code).join(RolePermission, RolePermission.permission_id == Permission.id)
        .join(UserRole, UserRole.role_id == RolePermission.role_id).where(UserRole.user_id == user_id))
    return {r[0] for r in rows.all()}


async def _codes_of_roles(db, role_ids) -> set[str]:
    if not role_ids:
        return set()
    rows = await db.execute(
        select(Permission.code).join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id.in_(role_ids)))
    return {r[0] for r in rows.all()}


async def _actor(db, user) -> tuple[bool, set[str]]:
    """(is the Company Admin, the permissions they hold now)."""
    is_owner = bool((await db.execute(select(User.is_owner).where(User.id == user.user_id))).scalar())
    return is_owner, await _codes_of_user(db, user.user_id)


async def _check_role_ids(db, company_id, role_ids) -> list:
    ids = list(dict.fromkeys(role_ids))
    if ids:
        found = {r[0] for r in (await db.execute(
            select(Role.id).where(Role.id.in_(ids), Role.company_id == company_id))).all()}
        if len(found) != len(ids):
            raise HTTPException(status_code=422, detail="One of the roles doesn't exist in this company.")
    return ids


async def _may_grant(db, user, role_ids) -> None:
    is_owner, mine = await _actor(db, user)
    if not is_owner:
        extra = await _codes_of_roles(db, role_ids) - mine
        if extra:
            raise HTTPException(status_code=403, detail=(
                "You can only give roles whose permissions you have yourself "
                f"({len(extra)} permission(s) in these roles are beyond your own)."))


async def _may_manage(db, user, target: User) -> None:
    if target.is_owner:
        raise HTTPException(status_code=403, detail="The Company Admin's account is managed by the platform owner.")
    is_owner, mine = await _actor(db, user)
    if not is_owner and (await _codes_of_user(db, target.id)) - mine:
        raise HTTPException(status_code=403, detail="You can only manage users whose access is within your own.")


async def _role_out(db, role: Role) -> RoleOut:
    result = await db.execute(
        select(RolePermission).where(RolePermission.role_id == role.id)
    )
    count = len(result.all())
    return RoleOut(
        id=role.id,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        permission_count=count,
    )


# ─── users ───────────────────────────────────────────────────────────────────

@router.get("/admin/users", response_model=ApiResponse)
async def list_users(user: AuthUser, db: DBSession):
    user.require("admin.users")
    result = await db.execute(
        select(User)
        .where(User.company_id == user.company_id)
        .order_by(User.full_name)
    )
    users = result.scalars().all()
    data = [await _user_out(db, u) for u in users]
    return ApiResponse(success=True, data=[d.model_dump() for d in data])


@router.post("/admin/users", response_model=ApiResponse, status_code=201)
async def create_user(body: UserCreate, user: AuthUser, db: DBSession):
    user.require("admin.users")
    # One email = one login across every company, whatever its case.
    email = normalize_email(body.email)
    exists = await db.execute(select(User.id).where(func.lower(User.email) == email))
    if exists.first():
        raise HTTPException(status_code=409, detail="Email already in use")
    role_ids = await _check_role_ids(db, user.company_id, body.role_ids)
    await _may_grant(db, user, role_ids)
    now = datetime.now(timezone.utc)
    new_user = User(
        company_id=user.company_id,
        email=email,
        hashed_password=hash_password(body.password),
        full_name=body.full_name,
        phone=body.phone,
        is_active=True,
        is_owner=False,
        must_change_password=True,   # the admin's password is a temporary one
        created_at=now,
        updated_at=now,
    )
    db.add(new_user)
    try:
        await db.flush()
    except IntegrityError:
        # Lost a race with another request creating the same email.
        await db.rollback()
        raise HTTPException(status_code=409, detail="Email already in use")
    for rid in role_ids:
        db.add(UserRole(user_id=new_user.id, role_id=rid))
    await db.commit()
    await db.refresh(new_user)
    return ApiResponse(success=True, data=(await _user_out(db, new_user)).model_dump(), message="User created")


@router.patch("/admin/users/{user_id}", response_model=ApiResponse)
async def update_user(user_id: UUID, body: UserUpdate, user: AuthUser, db: DBSession):
    user.require("admin.users")
    result = await db.execute(
        select(User).where(User.id == user_id, User.company_id == user.company_id)
    )
    target = result.scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    await _may_manage(db, user, target)
    if body.is_active is False and target.id == user.user_id:
        raise HTTPException(status_code=403, detail="You can't switch off your own account.")
    if body.full_name is not None:
        target.full_name = body.full_name
    if body.phone is not None:
        target.phone = body.phone
    if body.is_active is not None:
        if target.is_active and not body.is_active:
            await revoke_all_refresh_tokens(db, target.id)  # signs them out everywhere
        target.is_active = body.is_active
    target.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return ApiResponse(success=True, data=(await _user_out(db, target)).model_dump())


@router.post("/admin/users/{user_id}/roles", response_model=ApiResponse)
async def assign_roles(user_id: UUID, body: AssignRoleBody, user: AuthUser, db: DBSession):
    user.require("admin.users")
    result = await db.execute(
        select(User).where(User.id == user_id, User.company_id == user.company_id)
    )
    target = result.scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.is_owner:
        raise HTTPException(status_code=403, detail="The Company Admin always keeps the Administrator role.")
    await _may_manage(db, user, target)
    role_ids = await _check_role_ids(db, user.company_id, body.role_ids)
    await _may_grant(db, user, role_ids)
    await db.execute(delete(UserRole).where(UserRole.user_id == user_id))
    for rid in role_ids:
        db.add(UserRole(user_id=user_id, role_id=rid))
    await db.commit()
    return ApiResponse(success=True, message="Roles updated")


async def _target_for_help(db, user, user_id) -> User:
    target = (await db.execute(
        select(User).where(User.id == user_id, User.company_id == user.company_id))).scalar_one_or_none()
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if target.id == user.user_id:
        raise HTTPException(status_code=403, detail="Change your own password and 2FA in Settings → Security.")
    await _may_manage(db, user, target)
    return target


@router.post("/admin/users/{user_id}/temporary-password", response_model=ApiResponse)
async def issue_temporary_password(user_id: UUID, user: AuthUser, db: DBSession):
    """A new temporary password for a user who can't sign in: shown once, must be changed
    at sign-in; any lock is cleared and every session of theirs ends."""
    user.require("admin.users")
    target = await _target_for_help(db, user, user_id)
    password = temporary_password()
    target.hashed_password = hash_password(password)
    target.must_change_password = True
    target.failed_login_count = 0
    target.locked_until = None
    target.updated_at = datetime.now(timezone.utc)
    await revoke_all_refresh_tokens(db, target.id)
    await db.commit()
    return ApiResponse(success=True, data={"user": (await _user_out(db, target)).model_dump(),
                                           "temporary_password": password}, message="New temporary password issued")


@router.post("/admin/users/{user_id}/turn-off-2fa", response_model=ApiResponse)
async def turn_off_user_2fa(user_id: UUID, user: AuthUser, db: DBSession):
    """For a user who lost their authenticator: 2FA off, so they can sign in and set it up again."""
    user.require("admin.users")
    target = await _target_for_help(db, user, user_id)
    target.totp_enabled = False
    target.totp_secret = None
    target.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return ApiResponse(success=True, data=(await _user_out(db, target)).model_dump(), message="2FA turned off")


# ─── roles ───────────────────────────────────────────────────────────────────

@router.get("/admin/roles", response_model=ApiResponse)
async def list_roles(user: AuthUser, db: DBSession):
    user.require("admin.roles")
    result = await db.execute(
        select(Role)
        .where(Role.company_id == user.company_id)
        .order_by(Role.name)
    )
    roles = result.scalars().all()
    data = [await _role_out(db, r) for r in roles]
    return ApiResponse(success=True, data=[d.model_dump() for d in data])


async def _name_free(db, company_id, name: str, except_id=None) -> None:
    """Role names are unique per company, ignoring case."""
    q = select(Role.id).where(Role.company_id == company_id, func.lower(Role.name) == name.lower())
    if except_id:
        q = q.where(Role.id != except_id)
    if (await db.execute(q)).first():
        raise HTTPException(status_code=409, detail=f"A role called {name} already exists.")


async def _may_edit_role(db, user, role: Role, new_codes: set[str] | None = None) -> None:
    """Editing roles can't be used to gain access (D-301): a user may edit only roles whose
    permissions are all within theirs, and add only permissions they hold. The owner may do anything."""
    is_owner, mine = await _actor(db, user)
    if is_owner:
        return
    if (await _codes_of_roles(db, [role.id])) - mine:
        raise HTTPException(status_code=403, detail="You can only edit roles whose permissions are all within your own.")
    if new_codes is not None and new_codes - mine:
        raise HTTPException(status_code=403, detail=(
            f"You can only give permissions you have yourself ({len(new_codes - mine)} chosen are beyond your own)."))


@router.post("/admin/roles", response_model=ApiResponse, status_code=201)
async def create_role(body: RoleCreate, user: AuthUser, db: DBSession):
    user.require("admin.roles")
    await _name_free(db, user.company_id, body.name)
    now = datetime.now(timezone.utc)
    role = Role(
        company_id=user.company_id,
        name=body.name,
        description=body.description,
        is_system=False,
        created_at=now,
        updated_at=now,
    )
    db.add(role)
    await db.commit()
    await db.refresh(role)
    return ApiResponse(success=True, data=(await _role_out(db, role)).model_dump(), message="Role created")


@router.patch("/admin/roles/{role_id}", response_model=ApiResponse)
async def update_role(role_id: UUID, body: RoleUpdate, user: AuthUser, db: DBSession):
    user.require("admin.roles")
    result = await db.execute(
        select(Role).where(Role.id == role_id, Role.company_id == user.company_id)
    )
    role = result.scalar_one_or_none()
    if not role:
        raise HTTPException(status_code=404, detail="Role not found")
    if role.is_system:
        raise HTTPException(status_code=403, detail="Cannot modify system roles")
    await _may_edit_role(db, user, role)
    if body.name is not None:
        await _name_free(db, user.company_id, body.name, role.id)
        role.name = body.name
    if body.description is not None:
        role.description = body.description
    role.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return ApiResponse(success=True, data=(await _role_out(db, role)).model_dump())


@router.delete("/admin/roles/{role_id}", response_model=ApiResponse)
async def delete_role(role_id: UUID, user: AuthUser, db: DBSession):
    user.require("admin.roles")
    result = await db.execute(
        select(Role).where(Role.id == role_id, Role.company_id == user.company_id)
    )
    role = result.scalar_one_or_none()
    if not role:
        raise HTTPException(status_code=404, detail="Role not found")
    if role.is_system:
        raise HTTPException(status_code=403, detail="Cannot delete system roles")
    await _may_edit_role(db, user, role)
    holders = (await db.execute(select(func.count()).select_from(UserRole).where(UserRole.role_id == role.id))).scalar()
    if holders:
        raise HTTPException(status_code=409, detail=(
            f"{holders} user(s) have this role. Give them another role first, so nobody loses access by surprise."))
    await db.delete(role)
    await db.commit()
    return ApiResponse(success=True, message="Role deleted")


@router.get("/admin/roles/{role_id}/permissions", response_model=ApiResponse)
async def get_role_permissions(role_id: UUID, user: AuthUser, db: DBSession):
    user.require("admin.roles")
    result = await db.execute(
        select(Permission)
        .join(RolePermission, RolePermission.permission_id == Permission.id)
        .where(RolePermission.role_id == role_id)
        .order_by(Permission.code)
    )
    perms = result.scalars().all()
    return ApiResponse(success=True, data=[PermissionOut.model_validate(p).model_dump() for p in perms])


@router.put("/admin/roles/{role_id}/permissions", response_model=ApiResponse)
async def set_role_permissions(role_id: UUID, body: SetPermissionsBody, user: AuthUser, db: DBSession):
    user.require("admin.roles")
    result = await db.execute(
        select(Role).where(Role.id == role_id, Role.company_id == user.company_id)
    )
    role = result.scalar_one_or_none()
    if not role:
        raise HTTPException(status_code=404, detail="Role not found")
    if role.is_system:
        raise HTTPException(status_code=403, detail="Cannot modify system role permissions")
    ids = list(dict.fromkeys(body.permission_ids))
    codes = {r[0]: r[1] for r in (await db.execute(select(Permission.id, Permission.code).where(Permission.id.in_(ids)))).all()} if ids else {}
    if len(codes) != len(ids):
        raise HTTPException(status_code=422, detail="One of the permissions doesn't exist.")
    await _may_edit_role(db, user, role, set(codes.values()))
    await db.execute(delete(RolePermission).where(RolePermission.role_id == role_id))
    for pid in ids:
        db.add(RolePermission(role_id=role_id, permission_id=pid))
    await db.commit()
    return ApiResponse(success=True, message="Permissions updated")


# ─── permissions ─────────────────────────────────────────────────────────────

@router.get("/admin/permissions", response_model=ApiResponse)
async def list_permissions(user: AuthUser, db: DBSession):
    user.require("admin.roles")
    result = await db.execute(select(Permission).order_by(Permission.code))
    perms = result.scalars().all()
    return ApiResponse(success=True, data=[PermissionOut.model_validate(p).model_dump() for p in perms])


# ─── company ─────────────────────────────────────────────────────────────────

@router.get("/admin/company", response_model=ApiResponse)
async def get_company(user: AuthUser, db: DBSession):
    user.require("admin.settings")
    result = await db.execute(select(Company).where(Company.id == user.company_id))
    company = result.scalar_one_or_none()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    return ApiResponse(success=True, data=CompanyOut.model_validate(company).model_dump())


@router.put("/admin/company", response_model=ApiResponse)
async def update_company(body: CompanyUpdate, user: AuthUser, db: DBSession):
    user.require("admin.settings")
    result = await db.execute(select(Company).where(Company.id == user.company_id))
    company = result.scalar_one_or_none()
    if not company:
        raise HTTPException(status_code=404, detail="Company not found")
    data = body.model_dump(exclude_unset=True)
    data.pop("negative_stock_allowed", None)   # not used anywhere; no longer changeable
    if "name" in data and not data["name"]:
        raise HTTPException(status_code=422, detail="Company name is required")
    for k in ("fabric_variance_pct", "bill_alert_days"):
        if k in data and data[k] is None:
            data.pop(k)   # a blank default keeps the current one
    if data.get("gstin"):
        clash = (await db.execute(select(Company.name).where(
            func.upper(Company.gstin) == data["gstin"], Company.id != company.id))).scalars().first()
        if clash:
            raise HTTPException(status_code=409, detail=f"Another company ({clash}) already has GSTIN {data['gstin']}")
        data["state_code"] = int(data["gstin"][:2])   # the GSTIN decides the state code
    for field, val in data.items():
        setattr(company, field, val)
    company.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(company)
    return ApiResponse(success=True, data=CompanyOut.model_validate(company).model_dump(), message="Settings saved")


# ─── bank and cash accounts ──────────────────────────────────────────────────

@router.get("/admin/bank-accounts", response_model=ApiResponse)
async def list_bank_accounts(user: AuthUser, db: DBSession, include_inactive: bool = False):
    """The company's bank and cash accounts: managed in settings, picked on
    receipts, payments and invoices."""
    if not any(user.has_permission(p) for p in ("admin.settings", "finance.view", "sales.view")):
        user.require("admin.settings")
    q = select(CompanyBankAccount).where(CompanyBankAccount.company_id == user.company_id)
    if not include_inactive:
        q = q.where(CompanyBankAccount.is_active.is_(True))
    rows = (await db.execute(q.order_by(CompanyBankAccount.is_default.desc(), CompanyBankAccount.kind,
                                        func.lower(CompanyBankAccount.name)))).scalars().all()
    return ApiResponse(success=True, data=[BankAccountOut.model_validate(r).model_dump() for r in rows])


async def _save_bank_account(db, user, acct: CompanyBankAccount, body: BankAccountIn) -> CompanyBankAccount:
    clash = (await db.execute(select(CompanyBankAccount.id).where(
        CompanyBankAccount.company_id == user.company_id, func.lower(CompanyBankAccount.name) == body.name.lower(),
        CompanyBankAccount.id != acct.id))).first()
    if clash:
        raise HTTPException(409, f"An account named “{body.name}” already exists")
    now = datetime.now(timezone.utc)
    if body.is_default:
        # Only one default: choosing one clears the others.
        for other in (await db.execute(select(CompanyBankAccount).where(
                CompanyBankAccount.company_id == user.company_id, CompanyBankAccount.is_default.is_(True),
                CompanyBankAccount.id != acct.id))).scalars():
            other.is_default = False
            other.updated_at = now
        await db.flush()
    for k, v in body.model_dump().items():
        setattr(acct, k, v)
    acct.updated_at = now
    db.add(acct)
    await db.flush()
    await db.commit()
    await db.refresh(acct)
    return acct


@router.post("/admin/bank-accounts", response_model=ApiResponse, status_code=201)
async def create_bank_account(body: BankAccountIn, user: AuthUser, db: DBSession):
    user.require("admin.settings")
    # Not added to the session until checked: an autoflush would let the
    # name check find the new account itself.
    acct = CompanyBankAccount(id=uuid4(), company_id=user.company_id, name=body.name, kind=body.kind,
                              created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc))
    acct = await _save_bank_account(db, user, acct, body)
    return ApiResponse(success=True, data=BankAccountOut.model_validate(acct).model_dump(), message="Account added")


@router.put("/admin/bank-accounts/{bank_account_id}", response_model=ApiResponse)
async def update_bank_account(bank_account_id: UUID, body: BankAccountIn, user: AuthUser, db: DBSession):
    user.require("admin.settings")
    acct = (await db.execute(select(CompanyBankAccount).where(
        CompanyBankAccount.id == bank_account_id, CompanyBankAccount.company_id == user.company_id))).scalar_one_or_none()
    if acct is None:
        raise HTTPException(404, "Account not found")
    if acct.kind != body.kind:
        raise HTTPException(422, "An account can't change between bank and cash; add a new one instead")
    acct = await _save_bank_account(db, user, acct, body)
    return ApiResponse(success=True, data=BankAccountOut.model_validate(acct).model_dump(), message="Account saved")
