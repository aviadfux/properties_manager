---
name: first-run-registration
description: The first organization and manager are registered in the browser, only while the system is empty
metadata:
  type: project
---

Decided 2026-11-25 (user asked for "the option of the first registration"): while there are no users and no organizations, the manager app offers a first registration (company, name, email, password), then 2FA set-up. It creates the organization and its managing director through the database function `create_first_organization()` (SECURITY DEFINER, migration 0002); the API role still cannot create organizations otherwise. Once anyone exists it is gone for good; more users come from the manager (later) or `app.cli create-user`.

**Why:** the user wanted to start from the browser rather than the command line; a fresh deployment must not be claimable by a stranger.
**How to apply:** on a server it works only with `FIRST_RUN_CODE` set (unset = off; guesses rate-limited); remove the code after use. Keep the empty-system check inside the locked database function. See [[security-first]].
