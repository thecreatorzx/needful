import { runLibrary } from "./libcontract.mjs";
import { MemoryLibStore } from "./library.js";
runLibrary(
  "memory",
  () => new MemoryLibStore(),
  (s) => JSON.stringify([...s.rows.values()]),
);
