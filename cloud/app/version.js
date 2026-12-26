// The phone app files' version: bump together with `const V` in sw.js (a test checks they match). Logged as "shell=" on every open,
// so a log shows which copy of the app a phone was running.
export const SHELL = "v75";
// The PRODUCTION (release) version, shown on Status and logged as "release=". Same number as src/needful/__init__.py and pyproject.toml (a test checks all three).
// Rules in docs/versioning.md: it changes only when a build is shipped, not on every development edit.
export const RELEASE = "1.0.0";
