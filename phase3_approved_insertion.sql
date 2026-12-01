-- =============================================================================
-- DataStraw Phase 3 Synthetic Qualifications (24) & BACKUP Assignments (200)
-- Internally consistent synthetic dates matching existing seed baseline:
--   certified_on = 2025-02-01 (matches all 96 existing employee_qualifications)
--   valid_from   = 2026-01-01 (matches all 168 existing employee_assignments)
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_certified_on    DATE := DATE '2025-02-01'; -- Matches existing 96 synthetic qualification records
    v_effective_from  DATE := DATE '2026-01-01'; -- Matches existing 168 synthetic assignment records
    v_q_before        INTEGER;
    v_a_before        INTEGER;
    v_primary_before  INTEGER;
    v_backup_before   INTEGER;
    v_q_after         INTEGER;
    v_a_after         INTEGER;
    v_primary_after   INTEGER;
    v_backup_after    INTEGER;
    v_unqualified_cnt INTEGER;
BEGIN
    SELECT count(*) INTO v_q_before FROM employee_qualifications;
    SELECT count(*) INTO v_a_before FROM employee_assignments;
    SELECT count(*) INTO v_primary_before FROM employee_assignments WHERE assignment_type = 'PRIMARY';
    SELECT count(*) INTO v_backup_before  FROM employee_assignments WHERE assignment_type = 'BACKUP';

    IF v_q_before <> 96 OR v_a_before <> 168 OR v_primary_before <> 88 OR v_backup_before <> 80 THEN
        RAISE EXCEPTION 'Unexpected baseline counts (quals=%, asgs=%, primary=%, backup=%)', v_q_before, v_a_before, v_primary_before, v_backup_before;
    END IF;

    -- 1. Insert 24 intra-brand MULTI_PRIMARY qualifications (Q0097..Q0120)
    INSERT INTO employee_qualifications (qualification_id, employee_id, process_id, proficiency_level, is_active, certified_on)
    VALUES
        ('Q0097', 'E017', 'P002', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0098', 'E018', 'P003', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0099', 'E019', 'P004', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0100', 'E020', 'P002', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0101', 'E021', 'P003', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0102', 'E022', 'P004', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0103', 'E023', 'P002', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0104', 'E024', 'P003', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0105', 'E025', 'P004', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0106', 'E026', 'P002', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0107', 'E027', 'P003', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0108', 'E028', 'P004', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0109', 'E017', 'P003', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0110', 'E018', 'P004', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0111', 'E019', 'P002', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0112', 'E020', 'P003', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0113', 'E021', 'P004', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0114', 'E022', 'P002', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0115', 'E023', 'P003', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0116', 'E024', 'P004', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0117', 'E025', 'P002', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0118', 'E026', 'P003', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0119', 'E027', 'P004', 'INTERMEDIATE', TRUE, v_certified_on),
        ('Q0120', 'E028', 'P002', 'INTERMEDIATE', TRUE, v_certified_on);

    -- 2. Insert 200 BACKUP assignments (ASG0169..ASG0368, priority=2)
    INSERT INTO employee_assignments (assignment_id, employee_id, brand_id, process_id, assignment_type, priority, valid_from, valid_to, is_active, notes)
    VALUES
        ('ASG0169', 'E017', 'B017', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0170', 'E018', 'B017', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0171', 'E019', 'B017', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0172', 'E020', 'B018', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0173', 'E021', 'B018', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0174', 'E022', 'B018', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0175', 'E023', 'B019', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0176', 'E024', 'B019', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0177', 'E025', 'B019', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0178', 'E026', 'B020', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0179', 'E027', 'B020', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0180', 'E028', 'B020', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0181', 'E017', 'B017', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0182', 'E018', 'B017', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0183', 'E019', 'B017', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0184', 'E020', 'B018', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0185', 'E021', 'B018', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0186', 'E022', 'B018', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0187', 'E023', 'B019', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0188', 'E024', 'B019', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0189', 'E025', 'B019', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0190', 'E026', 'B020', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0191', 'E027', 'B020', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0192', 'E028', 'B020', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0193', 'E029', 'B011', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0194', 'E029', 'B011', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0195', 'E029', 'B011', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0196', 'E029', 'B011', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0197', 'E029', 'B012', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0198', 'E029', 'B012', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0199', 'E029', 'B012', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0200', 'E029', 'B012', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0201', 'E029', 'B013', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0202', 'E029', 'B013', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0203', 'E029', 'B013', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0204', 'E029', 'B013', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0205', 'E029', 'B014', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0206', 'E029', 'B014', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0207', 'E029', 'B014', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0208', 'E029', 'B014', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0209', 'E029', 'B015', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0210', 'E029', 'B015', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0211', 'E029', 'B015', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0212', 'E029', 'B015', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0213', 'E029', 'B016', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0214', 'E029', 'B016', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0215', 'E029', 'B016', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0216', 'E029', 'B016', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0217', 'E030', 'B011', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0218', 'E030', 'B011', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0219', 'E030', 'B011', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0220', 'E030', 'B011', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0221', 'E030', 'B012', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0222', 'E030', 'B012', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0223', 'E030', 'B012', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0224', 'E030', 'B012', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0225', 'E030', 'B013', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0226', 'E030', 'B013', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0227', 'E030', 'B013', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0228', 'E030', 'B013', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0229', 'E030', 'B014', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0230', 'E030', 'B014', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0231', 'E030', 'B014', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0232', 'E030', 'B014', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0233', 'E030', 'B015', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0234', 'E030', 'B015', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0235', 'E030', 'B015', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0236', 'E030', 'B015', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0237', 'E030', 'B016', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0238', 'E030', 'B016', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0239', 'E030', 'B016', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0240', 'E030', 'B016', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0241', 'E001', 'B005', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0242', 'E001', 'B005', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0243', 'E001', 'B005', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0244', 'E001', 'B009', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0245', 'E001', 'B009', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0246', 'E001', 'B009', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0247', 'E005', 'B009', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0248', 'E005', 'B009', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0249', 'E005', 'B009', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0250', 'E005', 'B013', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0251', 'E005', 'B013', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0252', 'E005', 'B013', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0253', 'E009', 'B013', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0254', 'E009', 'B013', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0255', 'E009', 'B013', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0256', 'E009', 'B001', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0257', 'E009', 'B001', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0258', 'E009', 'B001', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0259', 'E013', 'B001', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0260', 'E013', 'B001', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0261', 'E013', 'B001', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0262', 'E013', 'B005', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0263', 'E013', 'B005', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0264', 'E013', 'B005', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0265', 'E002', 'B006', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0266', 'E002', 'B006', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0267', 'E002', 'B006', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0268', 'E002', 'B010', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0269', 'E002', 'B010', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0270', 'E002', 'B010', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0271', 'E006', 'B010', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0272', 'E006', 'B010', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0273', 'E006', 'B010', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0274', 'E006', 'B014', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0275', 'E006', 'B014', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0276', 'E006', 'B014', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0277', 'E010', 'B014', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0278', 'E010', 'B014', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0279', 'E010', 'B014', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0280', 'E010', 'B002', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0281', 'E010', 'B002', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0282', 'E010', 'B002', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0283', 'E014', 'B002', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0284', 'E014', 'B002', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0285', 'E014', 'B002', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0286', 'E014', 'B006', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0287', 'E014', 'B006', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0288', 'E014', 'B006', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0289', 'E003', 'B007', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0290', 'E003', 'B007', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0291', 'E003', 'B007', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0292', 'E003', 'B011', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0293', 'E003', 'B011', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0294', 'E003', 'B011', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0295', 'E007', 'B011', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0296', 'E007', 'B011', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0297', 'E007', 'B011', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0298', 'E007', 'B015', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0299', 'E007', 'B015', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0300', 'E007', 'B015', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0301', 'E011', 'B015', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0302', 'E011', 'B015', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0303', 'E011', 'B015', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0304', 'E011', 'B003', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0305', 'E011', 'B003', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0306', 'E011', 'B003', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0307', 'E015', 'B003', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0308', 'E015', 'B003', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0309', 'E015', 'B003', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0310', 'E015', 'B007', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0311', 'E015', 'B007', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0312', 'E015', 'B007', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0313', 'E004', 'B008', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0314', 'E004', 'B008', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0315', 'E004', 'B008', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0316', 'E004', 'B012', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0317', 'E004', 'B012', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0318', 'E004', 'B012', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0319', 'E008', 'B012', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0320', 'E008', 'B012', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0321', 'E008', 'B012', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0322', 'E008', 'B016', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0323', 'E008', 'B016', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0324', 'E008', 'B016', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0325', 'E012', 'B016', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0326', 'E012', 'B016', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0327', 'E012', 'B016', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0328', 'E012', 'B004', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0329', 'E012', 'B004', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0330', 'E012', 'B004', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0331', 'E016', 'B004', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0332', 'E016', 'B004', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0333', 'E016', 'B004', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0334', 'E016', 'B008', 'P002', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0335', 'E016', 'B008', 'P003', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0336', 'E016', 'B008', 'P004', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0337', 'E017', 'B001', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0338', 'E021', 'B001', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0339', 'E021', 'B005', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0340', 'E025', 'B005', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0341', 'E025', 'B009', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0342', 'E017', 'B009', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0343', 'E017', 'B013', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0344', 'E021', 'B013', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0345', 'E018', 'B002', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0346', 'E022', 'B002', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0347', 'E022', 'B006', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0348', 'E026', 'B006', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0349', 'E026', 'B010', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0350', 'E018', 'B010', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0351', 'E018', 'B014', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0352', 'E022', 'B014', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0353', 'E019', 'B003', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0354', 'E023', 'B003', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0355', 'E023', 'B007', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0356', 'E027', 'B007', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0357', 'E027', 'B011', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0358', 'E019', 'B011', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0359', 'E019', 'B015', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0360', 'E023', 'B015', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0361', 'E020', 'B004', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0362', 'E024', 'B004', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0363', 'E024', 'B008', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0364', 'E028', 'B008', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0365', 'E028', 'B012', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0366', 'E020', 'B012', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0367', 'E020', 'B016', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)'),
        ('ASG0368', 'E024', 'B016', 'P001', 'BACKUP', 2, v_effective_from, NULL, TRUE, 'Synthetic assessment backup coverage (Phase 3)');

    -- 3. Post-insertion integrity assertions inside transaction
    SELECT count(*) INTO v_q_after FROM employee_qualifications;
    SELECT count(*) INTO v_a_after FROM employee_assignments;
    SELECT count(*) INTO v_primary_after FROM employee_assignments WHERE assignment_type = 'PRIMARY';
    SELECT count(*) INTO v_backup_after  FROM employee_assignments WHERE assignment_type = 'BACKUP';
    SELECT count(*) INTO v_unqualified_cnt
      FROM employee_assignments a
      LEFT JOIN employee_qualifications q
        ON q.employee_id = a.employee_id AND q.process_id = a.process_id AND q.is_active = TRUE
     WHERE a.is_active = TRUE AND q.qualification_id IS NULL;

    IF v_q_after <> 120 OR v_a_after <> 368 OR v_primary_after <> 88 OR v_backup_after <> 280 OR v_unqualified_cnt <> 0 THEN
        RAISE EXCEPTION 'Post-insert verification failed (quals=%, asgs=%, primary=%, backup=%, unqualified=%)', v_q_after, v_a_after, v_primary_after, v_backup_after, v_unqualified_cnt;
    END IF;
END $$;

COMMIT;

-- Post-commit verification queries:
SELECT count(*) AS total_quals, count(*) FILTER (WHERE is_active) AS active_quals FROM employee_qualifications;
SELECT assignment_type, count(*) FROM employee_assignments GROUP BY assignment_type ORDER BY assignment_type;
SELECT count(*) AS unqualified_active_assignments FROM employee_assignments a LEFT JOIN employee_qualifications q ON q.employee_id = a.employee_id AND q.process_id = a.process_id AND q.is_active = TRUE WHERE a.is_active = TRUE AND q.qualification_id IS NULL;
