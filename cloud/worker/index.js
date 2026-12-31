// Needful cloud Worker. Stores and returns blobs: no crypto, no analysis, no plaintext journal.
//   /v1/push, /v1/pull        owner token (TOKEN)           encrypted sync records (core.js)
//   /v1/library/submit        routine token (LIBRARY_TOKEN) write-only, public content
//   /v1/library/*             owner token                   pending, resolve, approved (library.js)
//   /v1/media/submit, known   routine token (LIBRARY_TOKEN) video and photo posts (media.js); /v1/media/* else: owner token
// Secrets are set with `wrangler secret put` on the laptop: never in a file, never in the zip.
import { handle as sync, MemoryRate } from "../core.js";
import { handle as library } from "../library.js";
import { handle as media } from "../media.js";
import { D1Store, D1LibStore, D1MediaStore, ensureMedia } from "./d1.js";

const rate = new MemoryRate(240); // per isolate: a speed bump, not a guarantee

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!url.pathname.startsWith("/v1/"))
      return env.ASSETS ? env.ASSETS.fetch(request) : new Response("not found", { status: 404 });
    const lib = await library(request, {
      store: new D1LibStore(env.DB),
      ownerToken: env.TOKEN,
      libraryToken: env.LIBRARY_TOKEN,
      rate,
    });
    if (lib) return lib;
    if (url.pathname.startsWith("/v1/media/")) await ensureMedia(env.DB);
    const med = await media(request, {
      store: new D1MediaStore(env.DB),
      ownerToken: env.TOKEN,
      libraryToken: env.LIBRARY_TOKEN,
      rate,
    });
    if (med) return med;
    return sync(request, { store: new D1Store(env.DB), token: env.TOKEN, rate });
  },
  async scheduled(_event, env) {
    // fills title_key on old library rows, 100 a run; costs one read once they are all done
    await new D1LibStore(env.DB).fillKeys();
  },
};
