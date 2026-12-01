-- =============================================================================
-- DataStraw SYMMETRIC_140 Backup Reduction Migration (Reversible Soft-Deactivation)
-- Target DB: datastraw_roster_recovery
-- Retains:   88 PRIMARY (untouched) + 140 BACKUP = 228 active assignments
-- Deactivates (is_active = FALSE): 140 redundant BACKUP assignments
-- Schema / Constraints / Architecture v5: UNCHANGED
-- =============================================================================
BEGIN;

DO $$
DECLARE
    v_total_active_before INTEGER;
    v_pri_active_before   INTEGER;
    v_bkp_active_before   INTEGER;
    v_bkp_inact_before    INTEGER;
    v_qual_active_before  INTEGER;
    v_target_match_cnt    INTEGER;
    v_non_backup_overlap  INTEGER;
    v_updated_cnt         INTEGER;
    v_total_active_after  INTEGER;
    v_pri_active_after    INTEGER;
    v_bkp_active_after    INTEGER;
    v_bkp_inact_after     INTEGER;
    v_unqualified_cnt     INTEGER;
    v_low_cov_cells       INTEGER;
BEGIN
    -- 1. Pre-execution baseline checks
    SELECT count(*) INTO v_total_active_before FROM employee_assignments WHERE is_active = TRUE;
    SELECT count(*) INTO v_pri_active_before   FROM employee_assignments WHERE is_active = TRUE AND assignment_type = 'PRIMARY';
    SELECT count(*) INTO v_bkp_active_before   FROM employee_assignments WHERE is_active = TRUE AND assignment_type = 'BACKUP';
    SELECT count(*) INTO v_bkp_inact_before    FROM employee_assignments WHERE is_active = FALSE;
    SELECT count(*) INTO v_qual_active_before  FROM employee_qualifications WHERE is_active = TRUE;

    IF v_total_active_before <> 368 OR v_pri_active_before <> 88 OR v_bkp_active_before <> 280 OR v_bkp_inact_before <> 0 OR v_qual_active_before <> 120 THEN
        RAISE EXCEPTION 'Pre-execution baseline mismatch (active=%, pri=%, bkp=%, inactive=%, quals=%)',
            v_total_active_before, v_pri_active_before, v_bkp_active_before, v_bkp_inact_before, v_qual_active_before;
    END IF;

    -- Verify all 140 target rows exist as active BACKUP and 0 are PRIMARY/TEMPORARY
    SELECT count(*) INTO v_target_match_cnt
      FROM employee_assignments
     WHERE assignment_id IN (
        'ASG0101', -- E030 | B001 | P001
        'ASG0102', -- E030 | B001 | P002
        'ASG0103', -- E030 | B001 | P003
        'ASG0104', -- E030 | B001 | P004
        'ASG0105', -- E030 | B002 | P001
        'ASG0106', -- E030 | B002 | P002
        'ASG0107', -- E030 | B002 | P003
        'ASG0108', -- E030 | B002 | P004
        'ASG0109', -- E030 | B003 | P001
        'ASG0110', -- E030 | B003 | P002
        'ASG0111', -- E030 | B003 | P003
        'ASG0112', -- E030 | B003 | P004
        'ASG0113', -- E030 | B004 | P001
        'ASG0114', -- E030 | B004 | P002
        'ASG0115', -- E030 | B004 | P003
        'ASG0116', -- E030 | B004 | P004
        'ASG0137', -- E029 | B009 | P001
        'ASG0138', -- E029 | B009 | P002
        'ASG0139', -- E029 | B009 | P003
        'ASG0140', -- E029 | B009 | P004
        'ASG0141', -- E029 | B010 | P001
        'ASG0142', -- E029 | B010 | P002
        'ASG0143', -- E029 | B010 | P003
        'ASG0144', -- E029 | B010 | P004
        'ASG0145', -- E030 | B005 | P001
        'ASG0146', -- E030 | B005 | P002
        'ASG0147', -- E030 | B005 | P003
        'ASG0148', -- E030 | B005 | P004
        'ASG0149', -- E030 | B006 | P001
        'ASG0150', -- E030 | B006 | P002
        'ASG0151', -- E030 | B006 | P003
        'ASG0152', -- E030 | B006 | P004
        'ASG0153', -- E030 | B007 | P001
        'ASG0154', -- E030 | B007 | P002
        'ASG0155', -- E030 | B007 | P003
        'ASG0156', -- E030 | B007 | P004
        'ASG0157', -- E030 | B008 | P001
        'ASG0158', -- E030 | B008 | P002
        'ASG0159', -- E030 | B008 | P003
        'ASG0160', -- E030 | B008 | P004
        'ASG0181', -- E017 | B017 | P003
        'ASG0182', -- E018 | B017 | P004
        'ASG0183', -- E019 | B017 | P002
        'ASG0184', -- E020 | B018 | P003
        'ASG0185', -- E021 | B018 | P004
        'ASG0186', -- E022 | B018 | P002
        'ASG0187', -- E023 | B019 | P003
        'ASG0188', -- E024 | B019 | P004
        'ASG0189', -- E025 | B019 | P002
        'ASG0190', -- E026 | B020 | P003
        'ASG0191', -- E027 | B020 | P004
        'ASG0192', -- E028 | B020 | P002
        'ASG0193', -- E029 | B011 | P001
        'ASG0194', -- E029 | B011 | P002
        'ASG0195', -- E029 | B011 | P003
        'ASG0196', -- E029 | B011 | P004
        'ASG0197', -- E029 | B012 | P001
        'ASG0198', -- E029 | B012 | P002
        'ASG0199', -- E029 | B012 | P003
        'ASG0200', -- E029 | B012 | P004
        'ASG0201', -- E029 | B013 | P001
        'ASG0202', -- E029 | B013 | P002
        'ASG0203', -- E029 | B013 | P003
        'ASG0204', -- E029 | B013 | P004
        'ASG0205', -- E029 | B014 | P001
        'ASG0206', -- E029 | B014 | P002
        'ASG0207', -- E029 | B014 | P003
        'ASG0208', -- E029 | B014 | P004
        'ASG0209', -- E029 | B015 | P001
        'ASG0210', -- E029 | B015 | P002
        'ASG0211', -- E029 | B015 | P003
        'ASG0212', -- E029 | B015 | P004
        'ASG0213', -- E029 | B016 | P001
        'ASG0214', -- E029 | B016 | P002
        'ASG0215', -- E029 | B016 | P003
        'ASG0216', -- E029 | B016 | P004
        'ASG0244', -- E001 | B009 | P002
        'ASG0245', -- E001 | B009 | P003
        'ASG0246', -- E001 | B009 | P004
        'ASG0250', -- E005 | B013 | P002
        'ASG0251', -- E005 | B013 | P003
        'ASG0252', -- E005 | B013 | P004
        'ASG0256', -- E009 | B001 | P002
        'ASG0257', -- E009 | B001 | P003
        'ASG0258', -- E009 | B001 | P004
        'ASG0262', -- E013 | B005 | P002
        'ASG0263', -- E013 | B005 | P003
        'ASG0264', -- E013 | B005 | P004
        'ASG0268', -- E002 | B010 | P002
        'ASG0269', -- E002 | B010 | P003
        'ASG0270', -- E002 | B010 | P004
        'ASG0274', -- E006 | B014 | P002
        'ASG0275', -- E006 | B014 | P003
        'ASG0276', -- E006 | B014 | P004
        'ASG0280', -- E010 | B002 | P002
        'ASG0281', -- E010 | B002 | P003
        'ASG0282', -- E010 | B002 | P004
        'ASG0286', -- E014 | B006 | P002
        'ASG0287', -- E014 | B006 | P003
        'ASG0288', -- E014 | B006 | P004
        'ASG0292', -- E003 | B011 | P002
        'ASG0293', -- E003 | B011 | P003
        'ASG0294', -- E003 | B011 | P004
        'ASG0298', -- E007 | B015 | P002
        'ASG0299', -- E007 | B015 | P003
        'ASG0300', -- E007 | B015 | P004
        'ASG0304', -- E011 | B003 | P002
        'ASG0305', -- E011 | B003 | P003
        'ASG0306', -- E011 | B003 | P004
        'ASG0310', -- E015 | B007 | P002
        'ASG0311', -- E015 | B007 | P003
        'ASG0312', -- E015 | B007 | P004
        'ASG0316', -- E004 | B012 | P002
        'ASG0317', -- E004 | B012 | P003
        'ASG0318', -- E004 | B012 | P004
        'ASG0322', -- E008 | B016 | P002
        'ASG0323', -- E008 | B016 | P003
        'ASG0324', -- E008 | B016 | P004
        'ASG0328', -- E012 | B004 | P002
        'ASG0329', -- E012 | B004 | P003
        'ASG0330', -- E012 | B004 | P004
        'ASG0334', -- E016 | B008 | P002
        'ASG0335', -- E016 | B008 | P003
        'ASG0336', -- E016 | B008 | P004
        'ASG0338', -- E021 | B001 | P001
        'ASG0340', -- E025 | B005 | P001
        'ASG0342', -- E017 | B009 | P001
        'ASG0344', -- E021 | B013 | P001
        'ASG0346', -- E022 | B002 | P001
        'ASG0348', -- E026 | B006 | P001
        'ASG0350', -- E018 | B010 | P001
        'ASG0352', -- E022 | B014 | P001
        'ASG0354', -- E023 | B003 | P001
        'ASG0356', -- E027 | B007 | P001
        'ASG0358', -- E019 | B011 | P001
        'ASG0360', -- E023 | B015 | P001
        'ASG0362', -- E024 | B004 | P001
        'ASG0364', -- E028 | B008 | P001
        'ASG0366', -- E020 | B012 | P001
        'ASG0368'  -- E024 | B016 | P001
     )
       AND assignment_type = 'BACKUP'
       AND is_active = TRUE;

    SELECT count(*) INTO v_non_backup_overlap
      FROM employee_assignments
     WHERE assignment_id IN (
        'ASG0101', -- E030 | B001 | P001
        'ASG0102', -- E030 | B001 | P002
        'ASG0103', -- E030 | B001 | P003
        'ASG0104', -- E030 | B001 | P004
        'ASG0105', -- E030 | B002 | P001
        'ASG0106', -- E030 | B002 | P002
        'ASG0107', -- E030 | B002 | P003
        'ASG0108', -- E030 | B002 | P004
        'ASG0109', -- E030 | B003 | P001
        'ASG0110', -- E030 | B003 | P002
        'ASG0111', -- E030 | B003 | P003
        'ASG0112', -- E030 | B003 | P004
        'ASG0113', -- E030 | B004 | P001
        'ASG0114', -- E030 | B004 | P002
        'ASG0115', -- E030 | B004 | P003
        'ASG0116', -- E030 | B004 | P004
        'ASG0137', -- E029 | B009 | P001
        'ASG0138', -- E029 | B009 | P002
        'ASG0139', -- E029 | B009 | P003
        'ASG0140', -- E029 | B009 | P004
        'ASG0141', -- E029 | B010 | P001
        'ASG0142', -- E029 | B010 | P002
        'ASG0143', -- E029 | B010 | P003
        'ASG0144', -- E029 | B010 | P004
        'ASG0145', -- E030 | B005 | P001
        'ASG0146', -- E030 | B005 | P002
        'ASG0147', -- E030 | B005 | P003
        'ASG0148', -- E030 | B005 | P004
        'ASG0149', -- E030 | B006 | P001
        'ASG0150', -- E030 | B006 | P002
        'ASG0151', -- E030 | B006 | P003
        'ASG0152', -- E030 | B006 | P004
        'ASG0153', -- E030 | B007 | P001
        'ASG0154', -- E030 | B007 | P002
        'ASG0155', -- E030 | B007 | P003
        'ASG0156', -- E030 | B007 | P004
        'ASG0157', -- E030 | B008 | P001
        'ASG0158', -- E030 | B008 | P002
        'ASG0159', -- E030 | B008 | P003
        'ASG0160', -- E030 | B008 | P004
        'ASG0181', -- E017 | B017 | P003
        'ASG0182', -- E018 | B017 | P004
        'ASG0183', -- E019 | B017 | P002
        'ASG0184', -- E020 | B018 | P003
        'ASG0185', -- E021 | B018 | P004
        'ASG0186', -- E022 | B018 | P002
        'ASG0187', -- E023 | B019 | P003
        'ASG0188', -- E024 | B019 | P004
        'ASG0189', -- E025 | B019 | P002
        'ASG0190', -- E026 | B020 | P003
        'ASG0191', -- E027 | B020 | P004
        'ASG0192', -- E028 | B020 | P002
        'ASG0193', -- E029 | B011 | P001
        'ASG0194', -- E029 | B011 | P002
        'ASG0195', -- E029 | B011 | P003
        'ASG0196', -- E029 | B011 | P004
        'ASG0197', -- E029 | B012 | P001
        'ASG0198', -- E029 | B012 | P002
        'ASG0199', -- E029 | B012 | P003
        'ASG0200', -- E029 | B012 | P004
        'ASG0201', -- E029 | B013 | P001
        'ASG0202', -- E029 | B013 | P002
        'ASG0203', -- E029 | B013 | P003
        'ASG0204', -- E029 | B013 | P004
        'ASG0205', -- E029 | B014 | P001
        'ASG0206', -- E029 | B014 | P002
        'ASG0207', -- E029 | B014 | P003
        'ASG0208', -- E029 | B014 | P004
        'ASG0209', -- E029 | B015 | P001
        'ASG0210', -- E029 | B015 | P002
        'ASG0211', -- E029 | B015 | P003
        'ASG0212', -- E029 | B015 | P004
        'ASG0213', -- E029 | B016 | P001
        'ASG0214', -- E029 | B016 | P002
        'ASG0215', -- E029 | B016 | P003
        'ASG0216', -- E029 | B016 | P004
        'ASG0244', -- E001 | B009 | P002
        'ASG0245', -- E001 | B009 | P003
        'ASG0246', -- E001 | B009 | P004
        'ASG0250', -- E005 | B013 | P002
        'ASG0251', -- E005 | B013 | P003
        'ASG0252', -- E005 | B013 | P004
        'ASG0256', -- E009 | B001 | P002
        'ASG0257', -- E009 | B001 | P003
        'ASG0258', -- E009 | B001 | P004
        'ASG0262', -- E013 | B005 | P002
        'ASG0263', -- E013 | B005 | P003
        'ASG0264', -- E013 | B005 | P004
        'ASG0268', -- E002 | B010 | P002
        'ASG0269', -- E002 | B010 | P003
        'ASG0270', -- E002 | B010 | P004
        'ASG0274', -- E006 | B014 | P002
        'ASG0275', -- E006 | B014 | P003
        'ASG0276', -- E006 | B014 | P004
        'ASG0280', -- E010 | B002 | P002
        'ASG0281', -- E010 | B002 | P003
        'ASG0282', -- E010 | B002 | P004
        'ASG0286', -- E014 | B006 | P002
        'ASG0287', -- E014 | B006 | P003
        'ASG0288', -- E014 | B006 | P004
        'ASG0292', -- E003 | B011 | P002
        'ASG0293', -- E003 | B011 | P003
        'ASG0294', -- E003 | B011 | P004
        'ASG0298', -- E007 | B015 | P002
        'ASG0299', -- E007 | B015 | P003
        'ASG0300', -- E007 | B015 | P004
        'ASG0304', -- E011 | B003 | P002
        'ASG0305', -- E011 | B003 | P003
        'ASG0306', -- E011 | B003 | P004
        'ASG0310', -- E015 | B007 | P002
        'ASG0311', -- E015 | B007 | P003
        'ASG0312', -- E015 | B007 | P004
        'ASG0316', -- E004 | B012 | P002
        'ASG0317', -- E004 | B012 | P003
        'ASG0318', -- E004 | B012 | P004
        'ASG0322', -- E008 | B016 | P002
        'ASG0323', -- E008 | B016 | P003
        'ASG0324', -- E008 | B016 | P004
        'ASG0328', -- E012 | B004 | P002
        'ASG0329', -- E012 | B004 | P003
        'ASG0330', -- E012 | B004 | P004
        'ASG0334', -- E016 | B008 | P002
        'ASG0335', -- E016 | B008 | P003
        'ASG0336', -- E016 | B008 | P004
        'ASG0338', -- E021 | B001 | P001
        'ASG0340', -- E025 | B005 | P001
        'ASG0342', -- E017 | B009 | P001
        'ASG0344', -- E021 | B013 | P001
        'ASG0346', -- E022 | B002 | P001
        'ASG0348', -- E026 | B006 | P001
        'ASG0350', -- E018 | B010 | P001
        'ASG0352', -- E022 | B014 | P001
        'ASG0354', -- E023 | B003 | P001
        'ASG0356', -- E027 | B007 | P001
        'ASG0358', -- E019 | B011 | P001
        'ASG0360', -- E023 | B015 | P001
        'ASG0362', -- E024 | B004 | P001
        'ASG0364', -- E028 | B008 | P001
        'ASG0366', -- E020 | B012 | P001
        'ASG0368'  -- E024 | B016 | P001
     )
       AND assignment_type <> 'BACKUP';

    IF v_target_match_cnt <> 140 OR v_non_backup_overlap <> 0 THEN
        RAISE EXCEPTION 'Target ID validation failed (matched_active_backup=%, non_backup_overlap=%)',
            v_target_match_cnt, v_non_backup_overlap;
    END IF;

    -- 2. Soft-deactivate the 140 redundant BACKUP assignments (preserves 88 PRIMARY + 140 SYMMETRIC BACKUP)
    UPDATE employee_assignments
       SET is_active = FALSE
     WHERE assignment_id IN (
        'ASG0101', -- E030 | B001 | P001
        'ASG0102', -- E030 | B001 | P002
        'ASG0103', -- E030 | B001 | P003
        'ASG0104', -- E030 | B001 | P004
        'ASG0105', -- E030 | B002 | P001
        'ASG0106', -- E030 | B002 | P002
        'ASG0107', -- E030 | B002 | P003
        'ASG0108', -- E030 | B002 | P004
        'ASG0109', -- E030 | B003 | P001
        'ASG0110', -- E030 | B003 | P002
        'ASG0111', -- E030 | B003 | P003
        'ASG0112', -- E030 | B003 | P004
        'ASG0113', -- E030 | B004 | P001
        'ASG0114', -- E030 | B004 | P002
        'ASG0115', -- E030 | B004 | P003
        'ASG0116', -- E030 | B004 | P004
        'ASG0137', -- E029 | B009 | P001
        'ASG0138', -- E029 | B009 | P002
        'ASG0139', -- E029 | B009 | P003
        'ASG0140', -- E029 | B009 | P004
        'ASG0141', -- E029 | B010 | P001
        'ASG0142', -- E029 | B010 | P002
        'ASG0143', -- E029 | B010 | P003
        'ASG0144', -- E029 | B010 | P004
        'ASG0145', -- E030 | B005 | P001
        'ASG0146', -- E030 | B005 | P002
        'ASG0147', -- E030 | B005 | P003
        'ASG0148', -- E030 | B005 | P004
        'ASG0149', -- E030 | B006 | P001
        'ASG0150', -- E030 | B006 | P002
        'ASG0151', -- E030 | B006 | P003
        'ASG0152', -- E030 | B006 | P004
        'ASG0153', -- E030 | B007 | P001
        'ASG0154', -- E030 | B007 | P002
        'ASG0155', -- E030 | B007 | P003
        'ASG0156', -- E030 | B007 | P004
        'ASG0157', -- E030 | B008 | P001
        'ASG0158', -- E030 | B008 | P002
        'ASG0159', -- E030 | B008 | P003
        'ASG0160', -- E030 | B008 | P004
        'ASG0181', -- E017 | B017 | P003
        'ASG0182', -- E018 | B017 | P004
        'ASG0183', -- E019 | B017 | P002
        'ASG0184', -- E020 | B018 | P003
        'ASG0185', -- E021 | B018 | P004
        'ASG0186', -- E022 | B018 | P002
        'ASG0187', -- E023 | B019 | P003
        'ASG0188', -- E024 | B019 | P004
        'ASG0189', -- E025 | B019 | P002
        'ASG0190', -- E026 | B020 | P003
        'ASG0191', -- E027 | B020 | P004
        'ASG0192', -- E028 | B020 | P002
        'ASG0193', -- E029 | B011 | P001
        'ASG0194', -- E029 | B011 | P002
        'ASG0195', -- E029 | B011 | P003
        'ASG0196', -- E029 | B011 | P004
        'ASG0197', -- E029 | B012 | P001
        'ASG0198', -- E029 | B012 | P002
        'ASG0199', -- E029 | B012 | P003
        'ASG0200', -- E029 | B012 | P004
        'ASG0201', -- E029 | B013 | P001
        'ASG0202', -- E029 | B013 | P002
        'ASG0203', -- E029 | B013 | P003
        'ASG0204', -- E029 | B013 | P004
        'ASG0205', -- E029 | B014 | P001
        'ASG0206', -- E029 | B014 | P002
        'ASG0207', -- E029 | B014 | P003
        'ASG0208', -- E029 | B014 | P004
        'ASG0209', -- E029 | B015 | P001
        'ASG0210', -- E029 | B015 | P002
        'ASG0211', -- E029 | B015 | P003
        'ASG0212', -- E029 | B015 | P004
        'ASG0213', -- E029 | B016 | P001
        'ASG0214', -- E029 | B016 | P002
        'ASG0215', -- E029 | B016 | P003
        'ASG0216', -- E029 | B016 | P004
        'ASG0244', -- E001 | B009 | P002
        'ASG0245', -- E001 | B009 | P003
        'ASG0246', -- E001 | B009 | P004
        'ASG0250', -- E005 | B013 | P002
        'ASG0251', -- E005 | B013 | P003
        'ASG0252', -- E005 | B013 | P004
        'ASG0256', -- E009 | B001 | P002
        'ASG0257', -- E009 | B001 | P003
        'ASG0258', -- E009 | B001 | P004
        'ASG0262', -- E013 | B005 | P002
        'ASG0263', -- E013 | B005 | P003
        'ASG0264', -- E013 | B005 | P004
        'ASG0268', -- E002 | B010 | P002
        'ASG0269', -- E002 | B010 | P003
        'ASG0270', -- E002 | B010 | P004
        'ASG0274', -- E006 | B014 | P002
        'ASG0275', -- E006 | B014 | P003
        'ASG0276', -- E006 | B014 | P004
        'ASG0280', -- E010 | B002 | P002
        'ASG0281', -- E010 | B002 | P003
        'ASG0282', -- E010 | B002 | P004
        'ASG0286', -- E014 | B006 | P002
        'ASG0287', -- E014 | B006 | P003
        'ASG0288', -- E014 | B006 | P004
        'ASG0292', -- E003 | B011 | P002
        'ASG0293', -- E003 | B011 | P003
        'ASG0294', -- E003 | B011 | P004
        'ASG0298', -- E007 | B015 | P002
        'ASG0299', -- E007 | B015 | P003
        'ASG0300', -- E007 | B015 | P004
        'ASG0304', -- E011 | B003 | P002
        'ASG0305', -- E011 | B003 | P003
        'ASG0306', -- E011 | B003 | P004
        'ASG0310', -- E015 | B007 | P002
        'ASG0311', -- E015 | B007 | P003
        'ASG0312', -- E015 | B007 | P004
        'ASG0316', -- E004 | B012 | P002
        'ASG0317', -- E004 | B012 | P003
        'ASG0318', -- E004 | B012 | P004
        'ASG0322', -- E008 | B016 | P002
        'ASG0323', -- E008 | B016 | P003
        'ASG0324', -- E008 | B016 | P004
        'ASG0328', -- E012 | B004 | P002
        'ASG0329', -- E012 | B004 | P003
        'ASG0330', -- E012 | B004 | P004
        'ASG0334', -- E016 | B008 | P002
        'ASG0335', -- E016 | B008 | P003
        'ASG0336', -- E016 | B008 | P004
        'ASG0338', -- E021 | B001 | P001
        'ASG0340', -- E025 | B005 | P001
        'ASG0342', -- E017 | B009 | P001
        'ASG0344', -- E021 | B013 | P001
        'ASG0346', -- E022 | B002 | P001
        'ASG0348', -- E026 | B006 | P001
        'ASG0350', -- E018 | B010 | P001
        'ASG0352', -- E022 | B014 | P001
        'ASG0354', -- E023 | B003 | P001
        'ASG0356', -- E027 | B007 | P001
        'ASG0358', -- E019 | B011 | P001
        'ASG0360', -- E023 | B015 | P001
        'ASG0362', -- E024 | B004 | P001
        'ASG0364', -- E028 | B008 | P001
        'ASG0366', -- E020 | B012 | P001
        'ASG0368'  -- E024 | B016 | P001
     )
       AND assignment_type = 'BACKUP'
       AND is_active = TRUE;

    GET DIAGNOSTICS v_updated_cnt = ROW_COUNT;
    IF v_updated_cnt <> 140 THEN
        RAISE EXCEPTION 'Expected exactly 140 updated rows, got %', v_updated_cnt;
    END IF;

    -- 3. Post-execution integrity assertions inside transaction
    SELECT count(*) INTO v_total_active_after FROM employee_assignments WHERE is_active = TRUE;
    SELECT count(*) INTO v_pri_active_after   FROM employee_assignments WHERE is_active = TRUE AND assignment_type = 'PRIMARY';
    SELECT count(*) INTO v_bkp_active_after   FROM employee_assignments WHERE is_active = TRUE AND assignment_type = 'BACKUP';
    SELECT count(*) INTO v_bkp_inact_after    FROM employee_assignments WHERE is_active = FALSE AND assignment_type = 'BACKUP';

    SELECT count(*) INTO v_unqualified_cnt
      FROM employee_assignments a
      LEFT JOIN employee_qualifications q
        ON q.employee_id = a.employee_id AND q.process_id = a.process_id AND q.is_active = TRUE
     WHERE a.is_active = TRUE AND q.qualification_id IS NULL;

    -- Every active (brand, process) cell must still retain >= 2 active eligible employees
    SELECT count(*) INTO v_low_cov_cells
      FROM (
          SELECT cr.brand_id, cr.process_id
            FROM coverage_requirements cr
            JOIN brands b ON b.brand_id = cr.brand_id
            LEFT JOIN employee_assignments a
              ON a.brand_id = cr.brand_id AND a.process_id = cr.process_id AND a.is_active = TRUE
           WHERE b.active = TRUE AND cr.is_active = TRUE
           GROUP BY cr.brand_id, cr.process_id
          HAVING count(DISTINCT a.employee_id) < 2
      ) sub;

    IF v_total_active_after <> 228 OR v_pri_active_after <> 88 OR v_bkp_active_after <> 140 OR v_bkp_inact_after <> 140 OR v_unqualified_cnt <> 0 OR v_low_cov_cells <> 0 THEN
        RAISE EXCEPTION 'Post-execution verification failed (active=%, pri=%, bkp_active=%, bkp_inactive=%, unqual=%, low_cov=%)',
            v_total_active_after, v_pri_active_after, v_bkp_active_after, v_bkp_inact_after, v_unqualified_cnt, v_low_cov_cells;
    END IF;
END $$;

COMMIT;

-- Post-commit verification queries
SELECT is_active, assignment_type, count(*) AS cnt
  FROM employee_assignments
 GROUP BY is_active, assignment_type
 ORDER BY is_active DESC, assignment_type;

SELECT count(*) AS qualifications_active FROM employee_qualifications WHERE is_active = TRUE;
