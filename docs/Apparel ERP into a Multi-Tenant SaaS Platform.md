# Implementation Instructions – Convert Existing Apparel ERP into a Multi-Tenant SaaS Platform

Act as a senior SaaS architect, backend engineer, frontend engineer and database security specialist.

I want you to evolve my existing Apparel ERP into a production-ready multi-tenant SaaS application.

This is an enhancement to the existing application, not a rebuild.

Your responsibility is to inspect, plan, implement, test and verify the changes phase by phase.

# 1. Business Objective

The application must support multiple independent companies using the same ERP application and infrastructure.

For example:

- Company A has its own users, styles, products, vendors, customers, inventory, purchase orders, production lots, sales and financial transactions.
- Company B has its own independent business data.
- Company A must never see or access Company B's data.
- Company B must never see or access Company A's data.

I am the Platform Owner.

I should have a separate Platform Admin account through which I can create and manage companies.

Each company should have its own Company Admin, who can manage users and business operations within that company.

Initially, only I should be able to create new companies. Do not implement public self-registration or subscription billing unless I explicitly request it.

# 2. Non-Negotiable Rules

Follow these rules throughout implementation:

1. Never run `git commit`, `git push`, amend commits or rewrite Git history.
2. Never discard or overwrite existing uncommitted changes.
3. Never reset the repository or use destructive Git commands.
4. Do not modify unrelated modules.
5. Do not rebuild existing functionality unnecessarily.
6. Reuse existing architecture, components, services, models and conventions.
7. Do not invent business rules or silently make assumptions.
8. Do not use frontend-supplied company IDs as the authority for tenant access.
9. Derive the authenticated user's company context securely on the backend.
10. Every database query and record lookup must enforce tenant ownership.
11. Do not copy operational data from one company to another during onboarding.
12. Do not use mock data in place of real backend functionality.
13. Do not introduce destructive database migrations.
14. Explain migration impact before executing database changes.
15. Preserve existing company data and functionality.
16. Do not automatically proceed to the next phase.
17. Do not begin a phase until I explicitly approve its implementation plan.

# 3. Mandatory Initial Inspection

Before modifying anything:

- Inspect the complete repository structure.
- Understand the frontend and backend architecture.
- Inspect authentication and authorization.
- Inspect company and user relationships.
- Inspect all database models and migrations.
- Inspect company-level data filtering.
- Inspect all major ERP modules and their relationships.
- Inspect background jobs, file uploads and document storage.
- Inspect existing deployment configuration.
- Review existing automated tests.
- Check Git status and preserve existing changes.

Verify the previous assessment independently.

The previous assessment reported that:

- Users already belong to companies.
- Most major tables contain company associations.
- The application currently has 62 companies, reportedly created by automated tests.
- There is no Platform Admin functionality.
- Login may have an email uniqueness issue across companies.
- Some child-record lookups may not validate parent ownership.
- All companies share one Render application and one Neon database.

Do not assume these findings are correct without inspecting the actual code and database structure.

# 4. Phased Implementation

Implement the following phases in order.

## Phase 1 – Multi-Tenant Architecture and Security Foundation

### Scope

- Audit the existing company-user relationship.
- Identify all tenant-aware tables.
- Identify tables without direct company association.
- Audit all backend queries and record lookups.
- Identify possible cross-company data access.
- Review authentication and tenant-context handling.
- Review background jobs, file storage and document access.
- Identify database indexes and constraints that require tenant awareness.
- Evaluate PostgreSQL Row-Level Security as an additional protection layer.

### Required outcome

Establish a reliable tenant isolation foundation.

Every authenticated company user must only access records belonging to their company.

### Security tests

Verify that Company A cannot:

- List Company B's records.
- Retrieve Company B's records using record IDs.
- Update or delete Company B's records.
- Access Company B's child records.
- Create transactions against Company B's parent records.
- Access Company B's files and attachments.

Also test nested APIs, indirect relationships and background operations.

### Approval gate

Before implementation, provide the exact files, database changes, security changes and test plan.

Wait for my approval.

## Phase 2 – Authentication and User Identity

### Scope

- Review the existing login implementation.
- Resolve the global email uniqueness issue.
- Ensure authentication identifies the correct user and company.
- Securely establish tenant context from the authenticated identity.
- Review password reset, sessions, tokens and logout.
- Review user creation and company membership.
- Preserve existing users and login functionality.

### Important

Do not introduce a new authentication system if the existing one can be safely improved.

### Approval gate

Present the migration strategy, compatibility risks and implementation plan. Wait for approval.

## Phase 3 – Platform Admin

### Scope

Create a separate Platform Admin area.

Only the Platform Owner should be able to access it.

Required capabilities:

- Platform Admin login/access.
- Company listing.
- Create a new company.
- View company details.
- Activate a company.
- Suspend/deactivate a company.
- View company status.
- Create the first Company Admin during company onboarding.

The Platform Admin should not be implemented as an ordinary Company Admin with unrestricted company access.

Maintain clear separation between platform-level and company-level permissions.

### Approval gate

Present the UI design, API structure, database changes and access-control strategy. Wait for approval.

## Phase 4 – Company Onboarding and Initialization

### Scope

When the Platform Admin creates a company:

1. Capture company details.
2. Create the company record.
3. Create its first Company Admin.
4. Initialize the required default configuration.
5. Make the company ready for login.

Inspect the existing setup script and reuse appropriate initialization logic.

Initial company configuration may include:

- Units.
- Default warehouse.
- Processes.
- Categories.
- Document numbering.

A newly created company must start with its own clean operational workspace.

Do not copy:

- Styles.
- Products.
- Vendors.
- Customers.
- Yarn stock.
- Fabric stock.
- Production lots.
- Purchase orders.
- Sales records.
- Financial transactions.
- Other operational data from existing companies.

Only initialize the required default configuration.

Make onboarding safe against duplicate execution and partial failures.

### Approval gate

Show the onboarding workflow, initialization rules, transaction handling and test cases. Wait for approval.

## Phase 5 – Complete Tenant Isolation Audit

### Scope

Perform a second comprehensive audit after the implementation.

Inspect every relevant module, API endpoint, service and database query.

Pay particular attention to:

- Style Master.
- Product Master.
- Yarn and Fabric Inventory.
- Warehouses.
- Vendors.
- Customers.
- Purchase Orders and PO Lines.
- Goods Receipts and GRN Lines.
- Production Lots and Lot Stages.
- Delivery Challans and Challan Lines.
- Sales Invoices and Invoice Lines.
- Payments and Accounts.
- Stock Transactions.
- Attachments and uploaded documents.

Ensure child records cannot be accessed through an ID without validating the ownership of their parent record.

Implement automated cross-tenant security tests.

### Required outcome

Provide a report showing:

- Endpoints tested.
- Modules tested.
- Vulnerabilities identified.
- Fixes applied.
- Automated tests passed and failed.
- Remaining risks.

### Approval gate

Wait for approval before making any additional security changes beyond the approved phase scope.

## Phase 6 – Production Readiness and Deployment

### Scope

Review the existing Render and Neon deployment.

Assess:

- Shared database and application architecture.
- Database connection pooling.
- Backups and restore procedures.
- Monitoring and logging.
- Tenant-level resource limits.
- File storage isolation.
- Database performance.
- Company activation and suspension behaviour.
- Deployment and migration safety.

Keep the shared database architecture initially unless there is a clear reason to change it.

Do not introduce separate databases for each company without approval.

### Required outcome

Provide a production-readiness checklist and deployment plan.

Do not deploy to production without my explicit approval.

# 5. Mandatory Execution Protocol

For every phase, follow these steps.

### Step 1 – Inspect

Inspect the relevant existing implementation before writing code.

### Step 2 – Explain

Explain how the existing functionality works and what needs to change.

### Step 3 – Plan

Provide:

- Business workflow.
- Technical approach.
- Exact files to modify or create.
- Database changes.
- API changes.
- Frontend changes.
- Security implications.
- Backward compatibility risks.
- Test cases.

### Step 4 – Ask for Approval

Wait for my explicit approval before implementation.

Do not interpret silence or an unrelated response as approval.

### Step 5 – Implement

Implement only the approved phase.

Do not include future-phase work unless it is explicitly approved as a dependency.

### Step 6 – Test

Run relevant automated tests and checks.

Verify existing functionality remains operational.

Do not claim success when tests have failed or have not been run.

### Step 7 – Report

Provide:

- Implementation summary.
- Files changed.
- Database migrations.
- APIs added or modified.
- Tests executed.
- Test results.
- Known limitations.
- Remaining risks.
- Git status and diff summary.

### Step 8 – Stop

Stop after completing the phase.

Do not start the next phase until I explicitly instruct you to continue.

# 6. Database and Data Safety

These rules apply to all phases:

- Preserve existing company records.
- Preserve existing user accounts.
- Preserve existing operational data.
- Do not delete the 62 companies without identifying their origin and obtaining approval.
- Do not modify production data as part of local testing.
- Use appropriate database migrations.
- Explain whether migrations are backward-compatible.
- Avoid destructive schema changes.
- Ensure new constraints do not unintentionally break existing records.
- Verify rollback or recovery options before risky migrations.

# 7. Git Rules

Before implementation, inspect `git status`.

Throughout the entire task:

- Never commit.
- Never push.
- Never amend commits.
- Never reset the repository.
- Never discard existing changes.
- Keep all work uncommitted for my review.

At the end of every phase, provide a summary of modified, created and untracked files.

# 8. Start Now

Begin with the initial repository inspection.

Your first response must contain:

1. Verified current architecture.
2. Existing tenant isolation mechanisms.
3. Authentication findings.
4. Security gaps.
5. Database findings.
6. Recommended phase dependencies.
7. Phase 1 implementation plan.
8. Clarifications required from me.

Do not modify any files during the initial inspection.

After presenting the assessment and Phase 1 plan, STOP and wait for my explicit approval.

Remember: We are building a multi-company SaaS ERP, not just creating another company record in the existing single-company application.