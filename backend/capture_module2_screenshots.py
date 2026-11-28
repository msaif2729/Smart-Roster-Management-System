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

def capture_all():
    print(f"Starting Module 2 screenshot capture to {OUT_DIR} and {BRAIN_DIR}...")
    driver = setup_driver()
    wait = WebDriverWait(driver, 15)

    try:
        # 1. Login as OPERATIONS_MANAGER to see full interactive controls
        print("\n--- Logging in as OPERATIONS_MANAGER ---")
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

        # List of views to capture
        views = [
            ("mod2_1_working_rules.png", "/working-rules", "Process Working Rules"),
            ("mod2_2_coverage_requirements.png", "/coverage-requirements", "Coverage Requirements"),
            ("mod2_3_holidays_calendar.png", "/holidays", "Public Holiday Calendar"),
            ("mod2_4_weekly_off_policies.png", "/weekly-off-policies", "Weekly-Off Policies"),
            ("mod2_5_employee_preferences.png", "/employee-preferences", "Employee Scheduling Preferences"),
            ("mod2_6_leave_requests.png", "/leave-requests", "Employee Leave Management"),
            ("mod2_7_employee_availability.png", "/availability", "Employee Daily Availability"),
            ("mod2_8_comp_offs.png", "/comp-offs", "Compensatory Off Management"),
            ("mod2_9_shifts.png", "/shifts", "Shift Configuration & Timings"),
            ("mod2_10_employee_capacity.png", "/employee-capacity", "Employee Capacity & Labor Compliance")
        ]

        for filename, path, title_text in views:
            print(f"\n--- Capturing {filename} ({path}) ---")
            driver.get(f"{BASE_URL}{path}")
            time.sleep(2.5) # Allow API calls to populate
            save_and_copy(driver, filename)

        print("\nAll 10 Module 2 screenshots captured successfully!")

    except Exception as e:
        print(f"Error during capture: {e}")
        import traceback
        traceback.print_exc()
        raise
    finally:
        driver.quit()

if __name__ == "__main__":
    capture_all()

