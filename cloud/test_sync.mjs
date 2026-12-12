// Run:  node --test cloud/   (no packages needed; uses Node's built-in SQLite)
import { runContract } from "./contract.mjs";
import { MemoryStore } from "./core.js";
runContract("memory", () => new MemoryStore());
