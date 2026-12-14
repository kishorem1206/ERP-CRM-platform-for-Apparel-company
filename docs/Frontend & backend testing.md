# Comprehensive ERP/CRM Frontend and Functional QA Audit

Act as a Senior QA Engineer, Frontend Engineer, and Backend Integration Tester.

I want you to conduct a comprehensive end-to-end QA audit of my existing ERP/CRM application.

The objective is to identify broken functionality, incomplete implementations, UI/UX issues, frontend interaction problems, backend integration failures, data persistence issues, and inconsistencies across the application.

**Important: Do not immediately start testing or modifying the code. Follow the phases below strictly.**

## PHASE 1 — Research and Application Discovery (READ-ONLY)

Before preparing the testing plan, thoroughly investigate the existing application.

### 1. Understand the architecture
Inspect:
- Frontend framework, structure, and routing.
- Backend framework and API architecture.
- Database schema and relationships.
- Authentication and authorization.
- Company-level and user-level data isolation.
- Shared components, layouts, forms, modals, tables, and reusable UI components.
- API endpoints and their frontend integrations.

Understand how the frontend communicates with the backend and how data flows through the application.

### 2. Discover every application page

Do not assume the pages based on documentation or the examples below.

Discover the actual pages from:
- Frontend routes.
- Sidebar navigation.
- Top navigation.
- Nested routes.
- Tabs and sub-pages.
- Dynamically accessible screens.
- Relevant modal-based workflows.

Create a complete inventory of all discovered pages.

Do not skip hidden, nested, or less frequently used pages.

### 3. Inventory every interactive element

For every discovered page, identify all interactive elements, including:

- Buttons.
- Save, Edit, Delete, Cancel, and Submit actions.
- Dropdowns and select fields.
- Search and filter controls.
- Date pickers.
- Tabs.
- Checkboxes and radio buttons.
- Modal and drawer actions.
- Table row actions.
- Pagination.
- Sorting.
- Navigation links.
- Expand/collapse controls.
- Import/export actions.
- File upload/download controls.
- Dynamic form fields.
- Multi-step workflows.

Identify the intended functionality of each element by inspecting the existing implementation, API integrations, and business logic.

### 4. Identify existing gaps

Before testing, identify:
- Buttons without implemented actions.
- Placeholder functionality.
- Missing API integrations.
- Incomplete forms.
- Frontend components with no backend connection.
- Backend endpoints that are not used by the frontend.
- Duplicate or inconsistent implementations.
- Potential data integrity issues.
- Existing error-handling weaknesses.

Do not make assumptions about intended functionality. If something is unclear, flag it.

## PHASE 2 — Prepare the QA Plan (WAIT FOR MY APPROVAL)

Based on your research, prepare a comprehensive QA plan.

### A. Application-wide coverage tracker

Create a persistent QA tracker covering every discovered application page.

Use the following status values:

- Pending
- In Progress
- Passed
- Failed
- Blocked
- Not Applicable

Example format (illustrative only; discover actual pages from the application):

| Page | UI Audit | Interaction Testing | Backend Verification | Overall Status |
|---|---|---|---|---|
| CRM Dashboard | Pending | Pending | Pending | Pending |
| Lead Management | Pending | Pending | Pending | Pending |
| Customer Master | Pending | Pending | Pending | Pending |
| Style Master | Pending | Pending | Pending | Pending |
| Yarn Master | Pending | Pending | Pending | Pending |
| Fabric Master | Pending | Pending | Pending | Pending |
| Production Lots | Pending | Pending | Pending | Pending |
| Inventory | Pending | Pending | Pending | Pending |
| Purchase Orders | Pending | Pending | Pending | Pending |
| Sales & Invoices | Pending | Pending | Pending | Pending |

These are examples, not a predefined page list.

The tracker must be based on the actual discovered application.

Maintain this tracker throughout the entire QA process. Update it immediately after completing each page.

Do not mark a page as Passed simply because the page loads successfully.

### B. Page-level test plan

For every page, prepare:
1. UI and layout checks.
2. Complete list of interactive elements.
3. Individual button and action test cases.
4. Form validation test cases.
5. Positive and negative test scenarios.
6. API integration checks.
7. Database persistence checks.
8. Error-handling checks.
9. Permission and company-level data isolation checks, wherever applicable.

### C. Testing sequence

Arrange pages in a logical testing order based on dependencies.

For example, master data should generally be tested before workflows that depend on those masters.

Explain why you selected the sequence.

### D. Risk classification

Classify identified issues as:
- Critical
- High
- Medium
- Low

Explain the potential business impact.

### E. Approval checkpoint

Present:
- Application architecture findings.
- Complete discovered page inventory.
- Application-wide coverage tracker.
- Interactive element inventory.
- Proposed test cases.
- Testing sequence.
- Potential risks and dependencies.

**STOP HERE. Do not start executing test cases until I review and approve the QA plan.**

## PHASE 3 — Execute QA One Page at a Time

After I approve the plan, begin testing.

**Strict rule: Test only ONE page at a time.**

Do not move to the next page until the current page has been fully tested, its results documented, and its tracker updated.

For each page, follow these steps.

### 1. Visual and UI testing

Inspect:
- Page layout and alignment.
- Spacing and consistency.
- Typography and readability.
- Responsive behaviour.
- Table layout and column widths.
- Form layout.
- Modal and drawer appearance.
- Overflow and scrolling.
- Loading, empty, and error states.
- Consistency with the rest of the application.

### 2. Exhaustive interaction testing

Click and test every interactive element individually.

Do not randomly click a few buttons and declare the page functional.

For each element:
- Verify that it is visible when expected.
- Verify that it is enabled or disabled correctly.
- Click it.
- Verify the expected action.
- Check the resulting UI state.
- Verify that the action can be completed or cancelled appropriately.
- Check for console errors and failed network requests.

Test all relevant dropdown options, tabs, filters, table actions, modal actions, and navigation controls.

If an action opens another screen or modal, test the resulting workflow too.

Do not skip buttons because they look similar. Test each instance and relevant context.

### 3. Frontend and backend verification

This is particularly important.

A button is not considered functional just because it responds visually.

For every data-related action, verify both frontend behaviour and actual backend outcome.

Examples:

**Create / Save**
- Enter valid data.
- Submit the form.
- Verify frontend validation.
- Verify the API request.
- Verify the backend response.
- Verify that the record is actually persisted in the database.
- Refresh the page and confirm that the saved record remains available.

**Edit**
- Change existing data.
- Save the changes.
- Verify the API request and response.
- Verify that the database record is updated.
- Refresh and confirm the updated values.

**Delete**
- Verify confirmation behaviour.
- Verify the backend deletion or intended archival behaviour.
- Confirm the record is no longer available as expected.
- Check dependent records and referential integrity.

**Search / Filter**
- Verify the frontend filtering.
- Verify API parameters where applicable.
- Confirm that the results match the requested criteria.

**Import / Export**
- Verify file validation.
- Verify the actual import operation.
- Check the resulting database records.
- Verify the exported file contents.

**Navigation**
- Verify the destination.
- Verify that the correct data is loaded.
- Verify that permissions are respected.

A success toast, closed modal, or changed UI state alone is not proof of successful backend execution.

### 4. Form validation testing

Test:
- Mandatory fields.
- Optional fields.
- Invalid formats.
- Duplicate records.
- Minimum and maximum values.
- Negative numbers where inappropriate.
- Decimal precision.
- Empty submissions.
- Invalid dropdown selections.
- Boundary conditions.
- Cross-field dependencies.

Verify that frontend validation and backend validation are consistent.

### 5. Multi-company and data isolation testing

Where applicable, verify that:
- One company's records are not visible to another company.
- Users cannot access another company's records by manipulating IDs or API requests.
- Create, update, delete, search, and export operations respect company boundaries.
- Master data and transactional records remain properly scoped.
- Permissions are enforced by the backend, not just hidden in the frontend.

Use designated test accounts and test data. Do not expose or modify real customer data.

### 6. Defect documentation

For every failed test, document:

| Field | Details |
|---|---|
| Page | Affected page |
| Element | Button, field, table, etc. |
| Expected Result | Intended behaviour |
| Actual Result | Observed behaviour |
| Severity | Critical / High / Medium / Low |
| Root Cause | If identifiable |
| Evidence | Screenshot, console error, API response |
| Recommended Fix | Specific suggested correction |

Do not silently fix issues while testing.

First document the issue and its root cause. Ask for approval before making code changes.

## PHASE 4 — Page Completion and Tracker Updates

After completing a page:

1. Update the application-wide coverage tracker.
2. Report the number of test cases executed.
3. Report passed, failed, and blocked test cases.
4. List all defects with severity.
5. Highlight any areas that could not be verified.
6. Summarise the page's frontend and backend health.

A page can only be marked Passed when all applicable planned tests have passed.

If defects remain, mark the page Failed or Blocked as appropriate.

Then STOP and wait for my instruction before moving to the next page.

Do not automatically proceed to another page.

## PHASE 5 — Final Application QA Report

Only after all discovered pages have been tested, prepare a consolidated report containing:

- Total pages discovered.
- Total pages tested.
- Total interactive elements tested.
- Total test cases executed.
- Pass/fail/blocked counts.
- Application-wide coverage tracker.
- Critical and high-severity defects.
- Frontend issues.
- Backend integration issues.
- Database persistence issues.
- Security and company-isolation issues.
- Incomplete functionality.
- Recommended fixes, prioritised by business impact.

Provide a clear overall assessment of application readiness.

## STRICT RULES

1. Research first. Planning second. Execution only after approval.
2. Never assume the application pages based on an example list.
3. Never skip an interactive element.
4. Test one page at a time.
5. Never mark something Passed without verifying its actual behaviour.
6. Verify frontend interactions and backend outcomes independently.
7. Verify database persistence for data-related operations.
8. Maintain the application-wide coverage tracker throughout testing.
9. Do not modify code during the audit without approval.
10. Do not delete, overwrite, or corrupt production data.
11. Use safe, isolated test data and clean up only test records that are safe to remove.
12. Do not hide failures or downgrade their severity to make the report look better.
13. Do not move to the next page without my instruction.

**Start with PHASE 1 only. Research the existing application thoroughly and then present PHASE 2 for my approval.**