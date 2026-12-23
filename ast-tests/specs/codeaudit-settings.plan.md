# CodeAudit Settings and New Project Test Plan

## Application Overview

CodeAudit is a web app that scans Python repositories for bugs, security risks and architecture drift. This plan covers the signed-in Profile settings page (profile details and password change) and the Create Project form. Every scenario starts from the seed test: a signed-in user on the Projects page with no projects.

## Test Scenarios

### 1. Settings and New Project

**Seed:** `tests/ai/seed.spec.ts`

#### 1.1. Profile shows the signed-in user's name and email

**File:** `tests/ai/generated/profile-shows-user-details.spec.ts`

**Steps:**
  1. Click the "Profile and Settings" link in the sidebar
    - expect: The "Profile and Settings" heading is visible
    - expect: The "Profile" tab is shown
  2. Look at the Profile card
    - expect: The "Full Name" field is filled with the user's name
    - expect: The "Email" field contains the user's email address
    - expect: The "Save Changes" button is visible

#### 1.2. Change password is refused when the current password is wrong

**File:** `tests/ai/generated/change-password-wrong-current.spec.ts`

**Steps:**
  1. Open /settings/profile
    - expect: The "Change password" section is visible
  2. Fill "Current Password" with "WrongPass1", and "New Password" and "Confirm New Password" with "NewPass123"
    - expect: All four password requirements show "(met)"
  3. Click "Change Password"
    - expect: The error "Current password is incorrect." is shown
    - expect: The "Current Password" field is marked invalid

#### 1.3. Create Project stays disabled until a source is ready

**File:** `tests/ai/generated/create-project-disabled-without-source.spec.ts`

**Steps:**
  1. Click "+ New Project" on the Projects page
    - expect: The URL is /projects/new
    - expect: The "Create Project" heading is visible
    - expect: GitHub repository is selected and the message "Connect GitHub first." is shown
    - expect: The "Create Project" button is disabled
  2. Type "AI plan project" in "Project name" and choose the "Local repository" source
    - expect: The "Local repository" dropdown is shown
    - expect: The text "No unlinked local repositories." is shown with an "Upload one" link
    - expect: The "Create Project" button is still disabled
  3. Click "Cancel"
    - expect: The user is back on /projects
