# Versioning

Two numbers, two jobs.

**Release (production) version: `1.0.0`.** What the owner has been given to use, and what a bug report refers to. Shown on both Status pages ("Needful 1.0.0") and logged as `release=` on every app start and phone open. It lives in three places that must match (a test enforces it): `src/needful/__init__.py` (`__version__`), `pyproject.toml` (`version`) and `cloud/app/version.js` (`RELEASE`).

- **MAJOR (2.0.0):** the app diverges from the current idea: a plan change, a new main part, something the owner would call a different app (for example the phone or server mode for other people, or video as a main part).
- **MINOR (1.1.0):** a shipped feature, a new screen or capability, a new step in the owner's checklist.
- **PATCH (1.0.1):** a shipped fix or polish with no new capability.
- It changes ONLY when a zip is handed to the owner for use, never for edits made along the way. Each release gets one line in the list below, with the date and the development build it shipped as.

**Development build: `v36` (phone shell) and `needful-shell-vN` (laptop service worker).** A cache-buster, bumped on every change to a phone file (`V` in `sw.js` and `SHELL` in `version.js` together, a test checks they match). It rises freely during development and is still logged (`shell=`). It means nothing to the owner except "is the phone running the newest files".

## Releases
- **1.0.0** (2026-12-17): the new look on phone and laptop (UI/UX remodel, plan section 18, including the full-screen Learn feed) on top of the proven logic of M0 to M10b. Development build v38.

**Redesign 2 note (2026-12-18, owner decision):** the release stays **1.0.0** while the mobile redesign and the Learn feed rework are being built. Fixes and development builds made along the way do NOT change it. Only after the owner says the redesign is finished is the next release number chosen (then the rules above apply to every later update).

