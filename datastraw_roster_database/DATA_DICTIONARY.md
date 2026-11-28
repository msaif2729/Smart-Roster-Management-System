# Data Dictionary – DataStraw Smart Roster

All records in this package are synthetic and intended for assessment/demo use.

## Master tables

- `employees`: Employee identity, employment status, pod membership and standard capacity.
- `pods`: Operational pods and their lead employee.
- `brands`: Client brands, staffing classification, region and timezone.
- `processes`: Reusable operational process catalogue (CS, ACC, NDR, RET).
- `employee_qualifications`: Processes each employee is trained/qualified to perform.
- `employee_assignments`: Effective-dated employee-to-brand-to-process relationship. `PRIMARY`, `BACKUP`, and `TEMPORARY` are distinct assignment types.

## Scheduling configuration

- `process_working_rules`: Per-brand/per-process weekday calendar and public-holiday policy. Weekday columns are booleans.
- `coverage_requirements`: Effective-dated minimum/maximum staffing and workload hours for each brand/process.
- `weekly_off_policies`: Number of weekly offs and whether the policy is fixed or flexible.
- `weekly_off_policy_days`: Optional fixed weekday rows (0=Monday ... 6=Sunday).
- `employee_preferences`: Soft preferences such as preferred day off. `weight` is the optimization penalty/priority.
- `public_holidays`: Regional public holiday dates.
- `employee_availability`: Date-specific available/unavailable override.
- `leave_requests`: Leave requests with PENDING/APPROVED/REJECTED/CANCELLED status.
- `comp_offs`: Compensatory time-off records.
- `shifts`: Shift templates.
- `employee_capacity`: Effective-dated daily/weekly working-hour limits and minimum rest between shifts.

## Roster lifecycle

- `roster_runs`: One generated monthly roster run, mode, solver status and objective metadata.
- `roster_assignments`: Employee-brand-process-date assignments produced by a run.
- `roster_conflicts`: Explainable validation/coverage issues.
- `roster_approvals`: Pod lead / operations manager approval decisions.
- `roster_change_logs`: Audit trail of manual edits, leave changes, regeneration and publishing.

## Important modelling notes

1. A brand's staffing type is descriptive. The solver must use actual effective-dated assignments, not infer eligibility from `staffing_type`.
2. A `BACKUP` assignment is eligible only when the scheduling policy allows backup activation. It should not automatically count as a primary resource. Ten single-primary sample brands have backup assignment records; their staffing_type remains SINGLE_PRIMARY.
3. Approved leave and approved comp-off block work. Pending leave does not block by default.
4. Brand/process operating calendars and employee availability are separate concepts.
5. Weekly off is separate from leave, comp-off and public holiday.
6. The sample model is daily-granularity. Shift-level no-overlap should use intervals if the business later requires start/end-time scheduling.
7. Strict mode keeps required coverage as a hard constraint. Diagnostic mode can use shortage slack variables and must never publish a roster with uncovered required coverage.
8. A single-primary brand may still have a designated backup assignment for contingency. Its `staffing_type` remains `SINGLE_PRIMARY`.
9. Sample data uses December 2026 as a demonstration month. Dates and fictional brand names can be changed.
10. The sample data deliberately includes a mix of 365-day, public-holiday-closed and Sunday/holiday-closed process calendars.
