// Setup and About me on the phone. The laptop sends `snap-profile`; each step is a form whose field NAMES are exactly the ones the laptop's
// own step savers read (profile/onboarding.py), and Save sends them as one `profile.save` command together with the step's revision
// (`base`). If the laptop's data for that step changed meanwhile, the laptop refuses ("stale") and nothing is overwritten.
// Pure functions first (tested in node), drawing last. All text goes in with textContent.

export const STEP_NAMES = {
  1: "Your areas",
  2: "Targets and meaning",
  3: "Your routine",
  4: "Topics",
  5: "Your goal",
  6: "Finish",
}; // the laptop calls step 6 "Devices"; the phone asks nothing there

// One field: { name, label, kind: text|time|number|area|select|check|multi, value, options?, hint?, group? }
export function fieldsFor(step, p) {
  const f = [];
  if (step === 1) {
    p.areas.forEach((a) => {
      f.push({ name: `label_${a.id}`, label: "Name", kind: "text", value: a.label, group: a.label });
      f.push({
        name: `archive_${a.id}`,
        label: "Stop using this area (old time keeps its name)",
        kind: "check",
        value: false,
        group: a.label,
      });
    });
    if (p.archived.length)
      f.push({
        name: "restore",
        label: "Bring back",
        kind: "multi",
        options: p.archived.map((a) => [a.id, a.label]),
        value: [],
        group: "Archived areas",
      });
    f.push({
      name: "new_areas",
      label: "New areas, one per line",
      kind: "area",
      value: "",
      ph: "Fitness\nReading",
      hint: "Name only. You set hours and meaning in the next step, after the laptop has added them.",
      group: "Add",
    });
    f.push({
      name: "chip_area",
      label: "Or tap examples",
      kind: "multi",
      options: p.ex_areas.map((x) => [x, x]),
      value: [],
      group: "Add",
    });
  } else if (step === 2) {
    p.areas.forEach((a) => {
      const g = a.label;
      f.push({ name: `hours_${a.id}`, label: "Hours per week", kind: "number", value: a.hours, group: g });
      f.push({
        name: `class_${a.id}`,
        label: "What it is for",
        kind: "select",
        value: a.class,
        group: g,
        options: [["", "not set"], ...p.classes.map((c) => [c, `${c}: ${p.class_help[c] || ""}`])],
      });
      f.push({
        fold: true,
        name: `desc_${a.id}`,
        label: "What counts as this (optional)",
        kind: "text",
        ph: "e.g. paid tasks, meetings, code review",
        value: a.description,
        group: g,
      });
      f.push({
        fold: true,
        name: `kw_${a.id}`,
        label: "Words that show up when you do it (optional)",
        kind: "text",
        value: a.keywords,
        group: g,
      });
      f.push({
        fold: true,
        name: `better_3m_${a.id}`,
        label: "Better in 3 months (optional)",
        kind: "text",
        ph: "e.g. solve medium problems in 25 minutes",
        value: a.better_3m,
        group: g,
      });
      f.push({
        fold: true,
        name: `short_run_${a.id}`,
        label: "What it does for you this week (optional)",
        kind: "text",
        value: a.short_run,
        group: g,
      });
      f.push({
        fold: true,
        name: `long_run_${a.id}`,
        label: "What it does for you in a year (optional)",
        kind: "text",
        value: a.long_run,
        group: g,
      });
    });
  } else if (step === 3) {
    p.anchors.forEach((a) => {
      f.push({ name: `an_${a.id}`, label: "Moment", kind: "text", value: a.name, group: a.name });
      f.push({ name: `at_${a.id}`, label: "Time", kind: "time", value: a.time, group: a.name });
      f.push({ name: `ar_${a.id}`, label: "Remove", kind: "check", value: false, group: a.name });
    });
    f.push({
      name: "chip_anchor",
      label: "Tap to add",
      kind: "multi",
      options: p.ex_anchors.filter((x) => !p.anchors.some((a) => a.name.toLowerCase() === x)).map((x) => [x, x]),
      value: [],
      group: "Add",
    });
    for (let i = 0; i < 3; i++) {
      f.push({
        name: `new_name_${i}`,
        label: "Your own moment",
        kind: "text",
        ph: "e.g. gym",
        value: "",
        group: "Add",
      });
      f.push({ name: `new_time_${i}`, label: "Time", kind: "time", value: "", group: "Add" });
    }
    f.push({
      name: "quiet_start",
      label: "Quiet hours start",
      kind: "time",
      value: p.quiet_start,
      group: "Quiet hours",
    });
    f.push({ name: "quiet_end", label: "Quiet hours end", kind: "time", value: p.quiet_end, group: "Quiet hours" });
  } else if (step === 4) {
    f.push({
      name: "topics",
      label: "Topics you want to follow, most important first, one per line",
      kind: "area",
      ph: "System design\nDistributed systems\nGerman news",
      value: p.topics.join("\n"),
    });
    f.push({ name: "region", label: "Region for news (optional)", kind: "text", value: p.region });
  } else if (step === 5) {
    f.push({
      name: "goal",
      label: "In one sentence: who do you want to become?",
      kind: "area",
      ph: "e.g. An engineer who ships calmly, keeps learning and still has time for family",
      value: p.goal,
    });
  }
  return f;
}

// Values the reader typed ({name: string | boolean | string[]}) -> the form dict the laptop expects. A checkbox is sent only when ticked.
export function collect(fields, values) {
  const form = {};
  fields.forEach((fd) => {
    const v = fd.name in values ? values[fd.name] : fd.value;
    if (fd.kind === "check") {
      if (v) form[fd.name] = "1";
    } else if (fd.kind === "multi") form[fd.name] = Array.isArray(v) ? v : [];
    else form[fd.name] = String(v == null ? "" : v);
  });
  return form;
}

// A draft (what was last sent for this step) stays on screen until the laptop's revision for the step changes, i.e. until it was applied.
export function startValues(fields, draft, rev) {
  const out = {};
  const use = draft && draft.base === rev;
  fields.forEach((fd) => {
    const d = use ? draft.form[fd.name] : undefined;
    out[fd.name] = fd.kind === "check" ? (use ? d === "1" : false) : d !== undefined ? d : fd.value;
  });
  return out;
}

export function progress(p, at) {
  // `at` = the step being looked at (the laptop's own step is where the work is up to)
  if (p.state === "done") return "Setup is done. You can change anything below.";
  const miss = p.missing.length ? ` Still needed: ${p.missing.map((m) => m[0]).join("; ")}.` : "";
  return `Step ${at || Math.min(p.step, 6)} of 6.${miss}`;
}

// ---- drawing ----
// Short choices become a segmented control, long ones selectable rows, numbers a stepper, yes/no a switch, examples wrapping chips (redesign 2).
const shortOf = (t) => {
  const i = t.indexOf(": ");
  return i > 0 ? t.slice(0, i) : t;
};
const helpOf = (t) => {
  const i = t.indexOf(": ");
  return i > 0 ? t.slice(i + 2) : "";
};
const nice = (t) => (t === "not set" ? "Not set" : t.charAt(0).toUpperCase() + t.slice(1));
export const useSegments = (options) => options.length <= 5 && options.every(([, t]) => nice(shortOf(t)).length <= 10);

export async function drawAbout(out, p, h) {
  const { el, btn, store, queue, runSync, syncSoon, redraw, stepNow } = h;
  out.append(el("h1", null, "Setup and About me"));
  if (!p) {
    out.append(
      el("p", null, "No profile from the laptop yet. Open the app on the laptop, press Sync now here, and come back."),
    );
    return;
  }
  const prog = el("div", "sprog");
  Object.entries(STEP_NAMES).forEach(([n, name]) => {
    const b = btn("", () => redraw(Number(n)), Number(n) < stepNow ? "sdone" : Number(n) === stepNow ? "scur" : "");
    b.setAttribute("aria-label", `Step ${n}: ${name}`);
    if (Number(n) === stepNow) b.setAttribute("aria-current", "step");
    prog.append(b);
  });
  out.append(prog, el("p", "hint", p.state === "done" ? progress(p, stepNow) : `Step ${stepNow} of 6.`));
  if (p.state !== "done" && p.missing.length)
    out.append(el("p", "setup-todo", `Still needed: ${p.missing.map((m) => m[0]).join("; ")}.`)); // a to-do, set apart from the step counter
  out.append(el("h2", "stitle", STEP_NAMES[stepNow]));
  if (stepNow === 4 || stepNow === 5)
    out.append(el("p", "hint", "Saved for later: this does not change Learn or Do yet."));
  if (stepNow === 6)
    out.append(
      el("p", "hint", p.state === "done" ? "Nothing to choose here." : "Nothing to choose here. Press Finish setup."),
    );
  const fields = fieldsFor(stepNow, p);
  const draft = await h.draft(stepNow);
  const vals = startValues(fields, draft, p.rev[String(stepNow)]);
  const form = el("form"),
    inputs = {};
  let group = null,
    box = null,
    extra = null;
  const segment = (options, current, onPick, note, label) => {
    // one pressed button at a time; the meaning of the pressed one shows underneath
    const seg = el("div", "seg"),
      all = [];
    seg.setAttribute("role", "group");
    if (label) seg.setAttribute("aria-label", label);
    const say = (v) => {
      if (note) {
        const o = options.find(([x]) => x === v);
        note.textContent = o ? (v === "" ? "Tap one to choose." : helpOf(o[1])) : "";
      }
    };
    options.forEach(([v, t]) => {
      const b = btn(nice(shortOf(t)), () => {
        all.forEach(([k, x]) => x.setAttribute("aria-pressed", String(k === v)));
        say(v);
        onPick(v);
      });
      b.setAttribute("aria-pressed", String(v === current));
      all.push([v, b]);
      seg.append(b);
    });
    say(current);
    return seg;
  };
  fields.forEach((fd) => {
    if (fd.group !== group) {
      group = fd.group;
      box = el("div", "fgroup");
      if (group) form.append(el("h3", "fhead", group));
      form.append(box);
    }
    const id = `f_${fd.name}`,
      main = box;
    if (fd.fold) {
      // the optional fields of an area sit behind one line; they are read and saved all the same
      if (!extra || extra.of !== main) {
        const filled = fields.filter((x) => x.group === fd.group && x.fold && String(vals[x.name] || "").trim()).length;
        extra = h.fold(main, `setup:${fd.group}`, `Optional details · ${filled} filled`);
        extra.of = main;
      }
      box = extra.body;
    }
    if (fd.kind === "multi") {
      const row = el("div", "fcell"),
        chosen = new Set(vals[fd.name]);
      inputs[fd.name] = () => [...chosen];
      row.append(el("span", "flabel", fd.label));
      const chips = el("div", "chips");
      fd.options.forEach(([v, lab]) => {
        const b = btn(
          lab,
          () => {
            chosen.has(v) ? chosen.delete(v) : chosen.add(v);
            b.setAttribute("aria-pressed", String(chosen.has(v)));
          },
          "chip",
        );
        b.setAttribute("aria-pressed", String(chosen.has(v)));
        chips.append(b);
      });
      row.append(chips);
      box.append(row);
    } else if (fd.kind === "check") {
      const row = el("label", "frow");
      row.append(el("span", "ftext", fd.label));
      const inp = el("input", "switch");
      inp.type = "checkbox";
      inp.id = id;
      inp.checked = !!vals[fd.name];
      inp.setAttribute("role", "switch");
      inputs[fd.name] = () => inp.checked;
      row.append(inp);
      box.append(row);
    } else if (fd.kind === "select") {
      const cur = String(vals[fd.name] == null ? "" : vals[fd.name]),
        cell = el("div", "fcell");
      cell.append(el("span", "flabel", fd.label));
      let value = cur;
      inputs[fd.name] = () => value;
      if (useSegments(fd.options)) {
        const note = el("span", "hint fnote");
        cell.append(
          segment(
            fd.options,
            cur,
            (v) => {
              value = v;
            },
            note,
            fd.label,
          ),
          note,
        );
      } else {
        const rows = el("div", "rowlist");
        fd.options.forEach(([v, t]) => {
          const r = el("label", "frow"),
            rd = el("input");
          rd.type = "radio";
          rd.name = id;
          rd.value = v;
          rd.checked = v === cur;
          rd.addEventListener("change", () => {
            value = v;
          });
          r.append(el("span", "ftext", nice(t)), rd);
          rows.append(r);
        });
        cell.append(rows);
      }
      box.append(cell);
    } else if (fd.kind === "number") {
      const row = el("div", "frow");
      row.append(el("label", "ftext", fd.label));
      row.firstChild.htmlFor = id;
      const st = el("div", "stepper"),
        inp = el("input");
      inp.type = "number";
      inp.id = id;
      inp.step = "0.5";
      inp.min = "0";
      inp.max = "168";
      inp.inputMode = "decimal";
      inp.placeholder = "0";
      inp.value = vals[fd.name];
      const bump = (d) => {
        const n = Math.min(168, Math.max(0, (parseFloat(inp.value) || 0) + d));
        inp.value = String(Math.round(n * 2) / 2);
      };
      const less = btn("−", () => bump(-1)),
        more = btn("+", () => bump(1));
      less.setAttribute("aria-label", "Less");
      more.setAttribute("aria-label", "More");
      st.append(less, inp, more);
      inputs[fd.name] = () => inp.value;
      row.append(st);
      box.append(row);
    } else if (fd.kind === "time") {
      const row = el("label", "frow");
      row.append(el("span", "ftext", fd.label));
      const inp = el("input");
      inp.type = "time";
      inp.id = id;
      inp.value = vals[fd.name];
      inputs[fd.name] = () => inp.value;
      row.append(inp);
      box.append(row);
    } else {
      const cell = el("div", "fcell"),
        lab = el("label", "flabel", fd.label);
      lab.htmlFor = id;
      cell.append(lab);
      let inp;
      if (fd.kind === "area") {
        inp = el("textarea", "short");
        inp.rows = 4;
      } else {
        inp = el("input");
        inp.type = "text";
      }
      if (h.suggest) h.suggest(inp); // the same word suggestions as in the Journal
      inp.id = id;
      inp.autocomplete = "off";
      inp.value = vals[fd.name];
      if (fd.ph) inp.placeholder = fd.ph;
      inputs[fd.name] = () => inp.value;
      cell.append(inp);
      if (fd.hint) cell.append(el("span", "hint", fd.hint));
      box.append(cell);
    }
    box = main;
  });
  if (stepNow === 3) {
    // one empty "Your own moment" is enough to start; more appear when asked for
    const rows = [1, 2].map((i) =>
      ["name", "time"]
        .map((k) => {
          const f = form.querySelector(`#f_new_${k}_${i}`);
          return f && f.closest(".fcell, .frow");
        })
        .filter(Boolean),
    );
    if (rows.every((r) => r.length === 2)) {
      rows.flat().forEach((r) => {
        r.hidden = true;
      });
      const addBox = rows[0][0].parentElement;
      let shown = 0;
      const more = btn(
        "Add another moment",
        () => {
          rows[shown].forEach((r) => {
            r.hidden = false;
          });
          shown++;
          if (shown >= rows.length) more.hidden = true;
        },
        "alt",
      );
      const cell = el("div", "fcell");
      cell.append(more);
      addBox.append(cell);
    }
  }
  const SENT =
    "Sent. The laptop applies it at its next check (up to about 4 minutes); then this screen updates. If the laptop changed this step meanwhile it refuses, and Status shows why.";
  const d1 = stepNow === 2 ? await h.draft(1) : null;
  const waiting = !!(d1 && d1.base === p.rev["1"]); // areas sent in step 1 that the laptop has not applied yet: step 2 would miss them
  const note = el(
    "p",
    "hint",
    waiting
      ? "Waiting for the laptop to apply your areas (step 1). This step opens again after its next update, so the new areas are included."
      : draft && draft.base === p.rev[String(stepNow)]
        ? SENT
        : stepNow < 6
          ? "Back and Next save what you changed."
          : "",
  ); // survives the redraw that follows a sync
  const kept = stepNow === 6 ? { llm_mode: p.llm_mode || "", phone_tracking: p.phone_tracking || "" } : {}; // not asked here (neither does anything yet): sent back as they are
  const current = () => {
    const values = {};
    fields.forEach((fd) => {
      values[fd.name] = inputs[fd.name]();
    });
    return { ...kept, ...collect(fields, values) };
  };
  const first = JSON.stringify(current());
  const doSave = async () => {
    const body = current();
    note.textContent = "Saving…";
    await store.set(`pdraft:${stepNow}`, { base: p.rev[String(stepNow)], form: body, at: Date.now() });
    await queue("profile.save", { step: stepNow, base: p.rev[String(stepNow)], form: body });
    runSync();
    note.textContent = SENT;
  };
  const save = btn(p.state === "done" ? "Save" : "Finish setup", doSave, null, "Saving…");
  const leave = async (to) => {
    if (!waiting && JSON.stringify(current()) !== first) await doSave();
    redraw(to);
  }; // Back and Next never throw away what you typed: a changed step is saved first
  out.swipe = (dir) => {
    const to = stepNow + dir;
    if (to < 1 || to > 6) return false;
    leave(to);
    return true;
  }; // a page swipe moves one step, saving a changed step first, like Back and Next
  if (waiting) save.disabled = true;
  form.addEventListener("submit", (e) => e.preventDefault());
  const bar = el("div", "sbar");
  if (stepNow > 1) bar.append(btn("Back", () => leave(stepNow - 1), "alt"));
  if (stepNow === 6 && p.state !== "done") bar.append(save); // on steps 1-5 Next and Back already save a changed step: one button fewer
  if (stepNow < 6) bar.append(btn("Next", () => leave(stepNow + 1), "alt"));
  out.append(form, bar, note);
  if (stepNow === 6 && p.apps.length) {
    out.append(el("h3", "fhead", "Apps that cost you time"));
    out.append(
      el(
        "p",
        "hint",
        "Your own choice, never guessed: tap what each app is for. Names here never include hidden sites.",
      ),
    );
    const list = el("div", "fgroup");
    for (const a of p.apps) {
      const key = `aclass:${a.device}|${a.app}`,
        mine = await store.get(key);
      const cur = mine && Date.now() - mine.at < 15 * 60000 ? mine.cls : a.cls; // your tap shows at once; the laptop's value takes over after 15 minutes
      const cell = el("div", "fcell");
      cell.append(el("span", "flabel", `${a.app} (${a.device}, ${a.minutes} min)`));
      const options = [["", "not set"], ...p.classes.map((c) => [c, c])];
      cell.append(
        segment(
          options,
          cur || "",
          async (c) => {
            await store.set(key, { cls: c, at: Date.now() });
            await queue("appclass.set", { device: a.device, app: a.app, cls: c });
            (syncSoon || runSync)();
          },
          null,
          `${a.app} is for`,
        ),
      );
      list.append(cell);
    }
    out.append(list);
  }
}
