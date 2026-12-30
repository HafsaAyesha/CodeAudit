# CodeAudit login and sign-up validation

## Application Overview

CodeAudit audits Python repositories. A visitor who is not signed in can reach the login page (/login) and the sign-up page (/register). This plan covers the checks both forms make in the browser before anything is sent to the server, so no account is needed. Every scenario starts signed out on the login page.

## Test Scenarios

### 1. Login form validation

**Seed:** `tests/playwright-and-ai/00-seed.spec.ts`

#### 1.1. Empty login form shows both errors

**File:** `tests/playwright-and-ai/03-generator-agent-login-empty-form.spec.ts`

**Steps:**
  1. Click "Log In" without filling in the form
    - expect: "Please enter a valid email address." is visible
    - expect: "Please enter your password." is visible

#### 1.2. Invalid email shows an email error

**File:** `tests/playwright-and-ai/03-generator-agent-login-invalid-email.spec.ts`

**Steps:**
  1. Type "not-an-email" in the Email field
  2. Type "Secret123" in the Password field
  3. Click "Log In"
    - expect: "Please enter a valid email address." is visible

### 2. Sign-up form validation

**Seed:** `tests/playwright-and-ai/00-seed.spec.ts`

#### 2.1. Valid password meets every rule

**File:** `tests/playwright-and-ai/03-generator-agent-signup-password-checklist.spec.ts`

**Steps:**
  1. Click "Create an account"
    - expect: "Create your CodeAudit account" is visible
  2. Type "Secret123" in the Password field
    - expect: All three rules are met

#### 2.2. Different passwords show an error

**File:** `tests/playwright-and-ai/03-generator-agent-signup-password-mismatch.spec.ts`

**Steps:**
  1. Click "Create an account"
  2. Type "Secret123" in the Password field
  3. Type "Different123" in the Confirm Password field
  4. Click "Create Account"
    - expect: "Passwords do not match." is visible
