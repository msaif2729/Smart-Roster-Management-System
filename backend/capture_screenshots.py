import os
import sys
import time
from pathlib import Path
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

BASE_URL = "http://localhost:5173"
OUT_DIR = Path(r"C:\Users\shoaib18\.gemini\antigravity\brain\bbad82ef-8e50-497b-bca6-8d3b02ba87bd\screenshots")
OUT_DIR.mkdir(parents=True, exist_ok=True)

def setup_driver():
    options = Options()
    options.binary_location = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    options.add_argument("--headless=new")
    options.add_argument("--window-size=1440,900")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    driver = webdriver.Chrome(options=options)
    driver.set_window_size(1440, 900)
    return driver

def capture_all():
    print(f"Starting screenshot capture to {OUT_DIR}...")
    driver = setup_driver()
    wait = WebDriverWait(driver, 10)

    try:
        # 1. Login Page
        print("\n--- 1. Capturing Login Page ---")
        driver.get(f"{BASE_URL}/login")
        driver.execute_script("localStorage.clear(); sessionStorage.clear();")
        driver.get(f"{BASE_URL}/login")
        time.sleep(1.5)
        
        # Verify elements
        wait.until(EC.presence_of_element_located((By.XPATH, "//h2[contains(text(), 'Welcome Back')]")))
        screenshot_path = OUT_DIR / "1_login_page.png"
        driver.save_screenshot(str(screenshot_path))
        print(f"Captured: {screenshot_path} ({screenshot_path.stat().st_size} bytes)")

        # 2. Login as ADMIN & Capture Admin Dashboard
        print("\n--- 2. Capturing ADMIN Dashboard ---")
        user_input = driver.find_element(By.CSS_SELECTOR, "input[type='text']")
        pass_input = driver.find_element(By.CSS_SELECTOR, "input[type='password']")
        user_input.clear()
        user_input.send_keys("admin")
        pass_input.clear()
        pass_input.send_keys("DataStraw@2026")
        
        submit_btn = driver.find_element(By.CSS_SELECTOR, "button[type='submit']")
        submit_btn.click()
        
        wait.until(EC.url_contains("/dashboard"))
        time.sleep(2.0) # Wait for live dashboard data to fetch
        screenshot_path = OUT_DIR / "2_admin_dashboard.png"
        driver.save_screenshot(str(screenshot_path))
        print(f"Captured: {screenshot_path} ({screenshot_path.stat().st_size} bytes)")

        # 6. Admin User Management Page (/users)
        print("\n--- 6. Capturing User Management (ADMIN only) ---")
        driver.get(f"{BASE_URL}/users")
        wait.until(EC.presence_of_element_located((By.XPATH, "//h1[contains(text(), 'User & RBAC Administration')]")))
        time.sleep(1.5) # Wait for users list
        screenshot_path = OUT_DIR / "6_user_management_admin.png"
        driver.save_screenshot(str(screenshot_path))
        print(f"Captured: {screenshot_path} ({screenshot_path.stat().st_size} bytes)")

        # 5. Logout Behavior
        print("\n--- 5. Capturing Logout Behavior ---")
        logout_btn = driver.find_element(By.CSS_SELECTOR, "button[title='Sign Out']")
        logout_btn.click()
        wait.until(EC.url_contains("/login"))
        time.sleep(1.5)
        screenshot_path = OUT_DIR / "5_logout_behavior.png"
        driver.save_screenshot(str(screenshot_path))
        print(f"Captured: {screenshot_path} ({screenshot_path.stat().st_size} bytes)")

        # 3. Login as OPERATIONS_MANAGER & Capture Ops Manager Dashboard
        print("\n--- 3. Capturing OPERATIONS_MANAGER Dashboard ---")
        user_input = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='text']")))
        pass_input = driver.find_element(By.CSS_SELECTOR, "input[type='password']")
        user_input.clear()
        user_input.send_keys("ops_manager")
        pass_input.clear()
        pass_input.send_keys("DataStraw@2026")
        
        submit_btn = driver.find_element(By.CSS_SELECTOR, "button[type='submit']")
        submit_btn.click()
        
        wait.until(EC.url_contains("/dashboard"))
        time.sleep(2.0)
        screenshot_path = OUT_DIR / "3_ops_manager_dashboard.png"
        driver.save_screenshot(str(screenshot_path))
        print(f"Captured: {screenshot_path} ({screenshot_path.stat().st_size} bytes)")

        # Log out ops_manager
        logout_btn = driver.find_element(By.CSS_SELECTOR, "button[title='Sign Out']")
        logout_btn.click()
        wait.until(EC.url_contains("/login"))
        time.sleep(1.0)

        # 4. Login as POD_LEAD & Capture Read-Only Dashboard
        print("\n--- 4. Capturing POD_LEAD Read-Only Dashboard ---")
        user_input = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "input[type='text']")))
        pass_input = driver.find_element(By.CSS_SELECTOR, "input[type='password']")
        user_input.clear()
        user_input.send_keys("pod_lead")
        pass_input.clear()
        pass_input.send_keys("DataStraw@2026")
        
        submit_btn = driver.find_element(By.CSS_SELECTOR, "button[type='submit']")
        submit_btn.click()
        
        wait.until(EC.url_contains("/dashboard"))
        # Wait for READ ONLY MODE badge
        wait.until(EC.presence_of_element_located((By.XPATH, "//*[contains(text(), 'READ ONLY MODE')]")))
        time.sleep(2.0)
        screenshot_path = OUT_DIR / "4_pod_lead_readonly_dashboard.png"
        driver.save_screenshot(str(screenshot_path))
        print(f"Captured: {screenshot_path} ({screenshot_path.stat().st_size} bytes)")

        print("\nAll 6 screenshots captured successfully!")

    finally:
        driver.quit()

if __name__ == "__main__":
    capture_all()

