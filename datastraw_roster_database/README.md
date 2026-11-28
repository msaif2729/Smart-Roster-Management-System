# DataStraw Smart Roster Management – Database Starter Pack

## Contents

- `schema.sql` – PostgreSQL DDL: tables, keys, checks and indexes.
- `seed_data.sql` – SQL inserts for all sample master and scheduling data.
- `data/` – CSV export of every seed table.
- `DATA_DICTIONARY.md` – Table definitions and modelling notes.
- `README.md` – Setup and import instructions.

## Dataset summary

- Employees: 30
- Pods: 4
- Brands: 20
- Single-primary brands: 16
- Multiple-primary brands: 4
- Processes: 4
- Employee assignments: 168
- Employee qualifications: 96
- Process working rules: 80
- Coverage requirements: 80
- Leave requests: 3
- Public holidays: 3

## Synthetic data notice

All employee names, email addresses and brand names are fictional demo data. The `example.com` email domain is intentionally used so the data cannot be mistaken for real contact details.

## PostgreSQL setup

Create a database:

```sql
CREATE DATABASE datastraw_roster;
```

Run the schema first, then seed data:

```bash
psql -d datastraw_roster -f schema.sql
psql -d datastraw_roster -f seed_data.sql
```

Or use pgAdmin Query Tool to execute `schema.sql` and then `seed_data.sql`.

## CSV import order

If importing CSV files instead of running `seed_data.sql`, use this dependency-aware order:

1. `pods.csv` (lead_employee_id is blank initially)
2. `employees.csv`
3. `pod_leads.csv` (update pod leads after employees exist)
4. `brands.csv`
5. `processes.csv`
6. `employee_qualifications.csv`
7. `employee_assignments.csv`
8. `process_working_rules.csv`
9. `coverage_requirements.csv`
10. `weekly_off_policies.csv`
11. `employee_preferences.csv`
12. `public_holidays.csv`
13. `employee_availability.csv`
14. `leave_requests.csv`
15. `comp_offs.csv`
16. `shifts.csv`
17. `employee_capacity.csv`

For CSV import, load `pods.csv` with blank lead IDs, load employees, then use `pod_leads.csv` to update pod lead assignments. The provided `seed_data.sql` follows the same safe order: it inserts pods with NULL leads, inserts employees, and then updates the pod leads.

## Sample business assumptions

- Weekly off policy: one flexible weekly off per employee per week.
- Employees may handle multiple processes on the same day if total assigned hours remain within capacity.
- Each employee has 8 daily and 48 weekly capacity hours in the sample.
- Four processes are represented: CS, ACC, NDR and RET.
- 16 brands have one primary dedicated employee; four brands have three primary employees.
- Two additional employees are cross-trained backup resources. They have backup assignment records for selected single-primary brands.
- Ten single-primary brands have backup assignment records to demonstrate backup activation; the brands remain classified by their single primary dedicated resource.
- Pending leave does not block scheduling; approved leave does.
- Holiday treatment is configured per brand/process working rule.
- The dataset is a starting point. Review coverage and availability before expecting every strict monthly roster run to be feasible.

## Important implementation note

`roster_runs`, `roster_assignments`, `roster_conflicts`, `roster_approvals` and `roster_change_logs` are created by the application at runtime. The seed file does not insert a pre-generated roster because roster assignments should be produced by the CP-SAT model, not fabricated.

## Suggested first verification queries

```sql
SELECT staffing_type, COUNT(*)
FROM brands
GROUP BY staffing_type;

SELECT COUNT(*) AS employee_count FROM employees;

SELECT b.brand_name, p.process_code, COUNT(*) AS primary_resources
FROM employee_assignments ea
JOIN brands b ON b.brand_id = ea.brand_id
JOIN processes p ON p.process_id = ea.process_id
WHERE ea.assignment_type = 'PRIMARY' AND ea.is_active = TRUE
GROUP BY b.brand_name, p.process_code
ORDER BY b.brand_name, p.process_code;

SELECT b.brand_name, p.process_code, c.minimum_staff, c.maximum_staff
FROM coverage_requirements c
JOIN brands b ON b.brand_id = c.brand_id
JOIN processes p ON p.process_id = c.process_id
ORDER BY b.brand_name, p.process_code;
```

## Next step

Use this database as the foundation for Module 1. Implement SQLAlchemy models and Alembic migrations from `schema.sql`, then build CRUD APIs for employees, brands, processes, pods and assignments.
