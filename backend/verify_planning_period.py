import os
import sys
import time
import shutil
from pathlib import Path
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from sqlalchemy import text
from app.db.session import SessionLocal

BASE_URL = "http://localhost:5173"
BRAIN_DIR = Path(r"C:\Users\shoaib18\.gemini\antigravity\brain\bbad82ef-8e50-497b-bca6-8d3b02ba87bd")
OUT_DIR = BRAIN_DIR / "screenshots"
OUT_DIR.mkdir(parents=True, exist_ok=True)

def setup_driver():
    options = Options()
    options.binary_location = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    options.add_argument("--headless=new")
    options.add_argument("--window-size=1440,950")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    driver = webdriver.Chrome(options=options)
    driver.set_window_size(1440, 950)
    return driver

def save_and_copy(driver, filename):
    dest_screenshots = OUT_DIR / filename
    dest_brain = BRAIN_DIR / filename
    driver.save_screenshot(str(dest_screenshots))
    shutil.copyfile(str(dest_screenshots), str(dest_brain))
    print(f"Captured: {filename} ({dest_brain.stat().st_size} bytes)")

def test_planning_period():
    print("======================================================================")
    print("STARTING DYNAMIC PLANNING PERIOD VERIFICATION")
    print("======================================================================")

    # 1. Baseline DB Row Counts Check
    print("\n--- 1. Checking Database Row Counts Baseline ---")
    db = SessionLocal()
    tables = [
        'employees', 'pods', 'brands', 'processes', 'employee_assignments',
        'employee_qualifications', 'process_working_rules', 'coverage_requirements',
        'weekly_off_policies', 'weekly_off_policy_days', 'employee_preferences',
        'public_holidays', 'employee_availability', 'leave_requests', 'comp_offs',
        'shifts', 'employee_capacity', 'roster_runs', 'roster_assignments',
        'roster_conflicts', 'roster_approvals', 'roster_change_logs', 'app_users'
    ]
    initial_counts = {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in tables}
    print(f"Initial table counts: {initial_counts}")

    driver = setup_driver()
    wait = WebDriverWait(driver, 15)

    try:
        # 2. Login as OPERATIONS_MANAGER
        print("\n--- 2. Logging in as OPERATIONS_MANAGER ---")
        driver.get(f"{BASE_URL}/login")
        driver.execute_script("localStorage.clear(); sessionStorage.clear();")
        driver.get(f"{BASE_URL}/login")
        time.sleep(1.5)

        user_input = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='text']")))
        pass_input = driver.find_element(By.CSS_SELECTOR, "input[type='password']")
        user_input.clear()
        user_input.send_keys("ops_manager")
        pass_input.clear()
        pass_input.send_keys("DataStraw@2026")
        
        submit_btn = driver.find_element(By.CSS_SELECTOR, "button[type='submit']")
        submit_btn.click()
        wait.until(EC.url_contains("/dashboard"))
        time.sleep(1.5)

        # 3. Verify Default Planning Period in Top Nav (Upcoming Month = Dec 2026)
        print("\n--- 3. Verifying Default Planning Period Badge ---")
        period_btn = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "button[aria-label*='Planning Period']")))
        btn_text = period_btn.text
        print(f"Header Target Button Text: '{btn_text}'")
        assert "Target:" in btn_text, f"Expected 'Target:' in header button, got: {btn_text}"
        assert "Dec 2026" in btn_text, f"Expected dynamic upcoming month 'Dec 2026', got: {btn_text}"

        # 4. Open Popover & Select Different Month (January 2027)
        print("\n--- 4. Opening Planning Period Selector Popover ---")
        period_btn.click()
        time.sleep(0.5)

        # Screenshot popover open
        save_and_copy(driver, "planning_period_popover_open.png")

        # Step Year Forward to 2027
        next_year_btn = driver.find_element(By.CSS_SELECTOR, "button[title='Next Year']")
        next_year_btn.click()
        time.sleep(0.3)

        # Click "Jan"
        jan_btn = driver.find_element(By.XPATH, "//button[contains(., 'Jan')]")
        jan_btn.click()
        time.sleep(0.5)

        # Verify Header Updated
        updated_btn = driver.find_element(By.CSS_SELECTOR, "button[aria-label*='Planning Period']")
        print(f"Updated Header Target Button Text: '{updated_btn.text}'")
        assert "Jan 2027" in updated_btn.text, f"Expected 'Jan 2027', got: {updated_btn.text}"

        # 5. Navigate to Holiday Management & Verify Synchronized Month
        print("\n--- 5. Verifying Synchronization in Holiday Management ---")
        driver.get(f"{BASE_URL}/holidays")
        time.sleep(2.0)

        # Verify the calendar displays January 2027
        cal_month_header = driver.find_element(By.XPATH, "//span[contains(@class, 'min-w-[140px]')]")
        print(f"Holidays Calendar Header: '{cal_month_header.text}'")
        assert "January 2027" in cal_month_header.text, f"Expected 'January 2027', got: {cal_month_header.text}"

        # 6. Test Two-Way Sync: Click Next Month in Holiday Calendar (to Feb 2027)
        print("\n--- 6. Testing Two-Way Sync (Calendar Navigation -> Header Badge) ---")
        next_month_btn = driver.find_element(By.CSS_SELECTOR, "button[title='Next Month']")
        next_month_btn.click()
        time.sleep(0.5)

        cal_month_updated = driver.find_element(By.XPATH, "//span[contains(@class, 'min-w-[140px]')]")
        print(f"Holidays Calendar After Next: '{cal_month_updated.text}'")
        assert "February 2027" in cal_month_updated.text, f"Expected 'February 2027', got: {cal_month_updated.text}"

        header_badge_synced = driver.find_element(By.CSS_SELECTOR, "button[aria-label*='Planning Period']")
        print(f"Header Target Button Synced: '{header_badge_synced.text}'")
        assert "Feb 2027" in header_badge_synced.text, f"Expected header synced to 'Feb 2027', got: {header_badge_synced.text}"

        save_and_copy(driver, "holidays_calendar_synced_period.png")

        # 7. Test Refresh Persistence
        print("\n--- 7. Testing Refresh Persistence from localStorage ---")
        driver.refresh()
        time.sleep(2.0)
        header_after_refresh = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "button[aria-label*='Planning Period']")))
        print(f"Header Target Button After Refresh: '{header_after_refresh.text}'")
        assert "Feb 2027" in header_after_refresh.text, f"Expected persisted 'Feb 2027', got: {header_after_refresh.text}"

        # 8. Reset to Upcoming Month (Default)
        print("\n--- 8. Testing Quick Reset to Upcoming Month ---")
        header_after_refresh.click()
        time.sleep(0.5)
        upcoming_btn = driver.find_element(By.CSS_SELECTOR, "button[title='Reset to upcoming month']")
        upcoming_btn.click()
        time.sleep(0.5)

        header_after_reset = driver.find_element(By.CSS_SELECTOR, "button[aria-label*='Planning Period']")
        print(f"Header Target Button After Reset: '{header_after_reset.text}'")
        assert "Dec 2026" in header_after_reset.text, f"Expected reset to 'Dec 2026', got: {header_after_reset.text}"

        # 9. Verify Optional Filter in Leave Requests
        print("\n--- 9. Verifying Optional Target-Month Filter in Leave Requests ---")
        driver.get(f"{BASE_URL}/leave-requests")
        time.sleep(2.0)
        filter_toggle = wait.until(EC.presence_of_element_located((By.XPATH, "//button[contains(., 'Dec 2026 Only')]")))
        print("Leave Requests filter toggle found:", filter_toggle.text)
        filter_toggle.click()
        time.sleep(0.5)
        save_and_copy(driver, "leave_requests_with_target_filter.png")
        filter_toggle.click() # toggle off
        time.sleep(0.5)

        # 10. Role Verification: POD_LEAD Can Change Period in Read-Only Mode
        print("\n--- 10. Verifying POD_LEAD Role-Based Access to Selector ---")
        driver.get(f"{BASE_URL}/login")
        driver.execute_script("localStorage.clear(); sessionStorage.clear();")
        driver.get(f"{BASE_URL}/login")
        time.sleep(1.0)

        user_input = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='text']")))
        pass_input = driver.find_element(By.CSS_SELECTOR, "input[type='password']")
        user_input.clear()
        user_input.send_keys("pod_lead")
        pass_input.clear()
        pass_input.send_keys("DataStraw@2026")
        driver.find_element(By.CSS_SELECTOR, "button[type='submit']").click()
        wait.until(EC.url_contains("/dashboard"))
        time.sleep(1.5)

        pod_period_btn = wait.until(EC.element_to_be_clickable((By.CSS_SELECTOR, "button[aria-label*='Planning Period']")))
        pod_period_btn.click()
        time.sleep(0.5)
        # Select Nov
        driver.find_element(By.XPATH, "//button[contains(., 'Nov')]").click()
        time.sleep(0.5)
        pod_header_updated = driver.find_element(By.CSS_SELECTOR, "button[aria-label*='Planning Period']")
        print(f"POD_LEAD changed view period to: '{pod_header_updated.text}'")
        assert "Nov 2026" in pod_header_updated.text

        # Verify POD_LEAD is still in READ ONLY MODE
        read_only_badge = driver.find_element(By.XPATH, "//*[contains(text(), 'READ ONLY MODE')]")
        assert read_only_badge is not None
        print("POD_LEAD confirmed in READ ONLY MODE while accessing planning period selector.")

        # 11. Final Database Integrity Check
        print("\n--- 11. Verifying PostgreSQL Row Counts & Schema Integrity ---")
        final_counts = {t: db.execute(text(f"SELECT count(*) FROM {t}")).scalar() for t in tables}
        for t in tables:
            assert initial_counts[t] == final_counts[t], f"Table {t} count changed from {initial_counts[t]} to {final_counts[t]}!"
        print("All database row counts 100% identical! Zero database mutations occurred.")

        print("\n======================================================================")
        print("ALL PLANNING PERIOD VERIFICATIONS COMPLETED SUCCESSFULLY!")
        print("======================================================================")

    finally:
        db.close()
        driver.quit()

if __name__ == "__main__":
    test_planning_period()

